#!/usr/bin/env python3
"""QTrade只读用户及群查询。Python 3.10+，仅依赖标准库，不内置凭据。"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import getpass
import hashlib
import html
import http.client
import json
import os
from pathlib import Path
import re
import socket
import ssl
import sys
import time
import urllib.parse

HOSTS = {'production': 'www.qtrade.com.cn', 'prl': 'prl.qtrade.com.cn'}
USER_PATH = '/qtrade-rest/v1/common/secondary/user'
GROUP_PATH = '/open_api/organization/userGroup/getUserGroupList'
TZ = dt.timezone(dt.timedelta(hours=8))


def now():
    return dt.datetime.now(TZ).isoformat(timespec='seconds')


def sign_request(body: bytes, params: dict, key: str) -> str:
    canonical = '&'.join(f'{name}={params[name]}' for name in sorted(params) if name != 'sign')
    return hashlib.md5(body + (canonical + '&appKey=' + key).encode('utf-8')).hexdigest()


class QueryError(Exception):
    """可安全显示的查询错误，不包含凭据或签名URL。"""


class Client:
    def __init__(self, environment, app_id, key, interval=0.6, timeout=25):
        if environment not in HOSTS or not re.fullmatch(r'\d{9}', app_id) or not key:
            raise QueryError('环境、9位appid或密钥缺失/格式错误')
        self.host = HOSTS[environment]
        self.app_id = app_id
        self.key = key
        self.interval = max(0.55, interval)
        self.timeout = timeout
        self.previous_start = 0.0

    def post(self, path, payload, code_field):
        if path not in (USER_PATH, GROUP_PATH):
            raise QueryError('禁止调用白名单之外的接口')
        remaining = self.interval - (time.monotonic() - self.previous_start)
        if remaining > 0:
            time.sleep(remaining)
        body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        params = {'timestamp': str(time.time_ns() // 1_000_000)}
        if path == USER_PATH:
            params.update(app_id=self.app_id, format='json', sign_method='md5')
        else:
            params['appId'] = self.app_id
        signature = sign_request(body, params, self.key)
        params['sign'] = signature
        meta = {'requested_at': now(), 'endpoint': f'https://{self.host}{path}',
                'method': 'POST', 'http_status': None, 'business_code': None,
                'api_success': False, 'request_body_sha256': hashlib.sha256(body).hexdigest(),
                'query_parameter_names': sorted(params), 'response_sha256': None,
                'tls_verified': False, 'request_sent': False}
        connection = http.client.HTTPSConnection(self.host, timeout=self.timeout,
                                                 context=ssl.create_default_context())
        response_data = None
        try:
            connection.connect()
            meta.update(tls_verified=True, tls_version=connection.sock.version(),
                        peer_ip=connection.sock.getpeername()[0])
            self.previous_start = time.monotonic()
            connection.request('POST', path + '?' + urllib.parse.urlencode(params), body=body,
                               headers={'Content-Type': 'application/json;charset=UTF-8'})
            meta['request_sent'] = True
            response = connection.getresponse()
            meta.update(http_status=response.status, server_date=response.getheader('Date'))
            raw = response.read(32 * 1024 * 1024 + 1)
            if len(raw) > 32 * 1024 * 1024:
                raise QueryError('响应超过32MiB，停止解析')
            meta.update(response_bytes=len(raw), response_sha256=hashlib.sha256(raw).hexdigest())
            try:
                response_data = json.loads(raw)
            except (ValueError, UnicodeError):
                raise QueryError('服务返回非JSON内容；正文未打印') from None
            if not isinstance(response_data, dict):
                raise QueryError('响应顶层不是JSON对象')
            code = response_data.get(code_field)
            message = str(response_data.get('msg' if code_field == 'code' else 'retmsg', ''))
            message = message.replace(self.key, '[REDACTED]').replace(signature, '[REDACTED]')
            meta.update(business_code=code, business_message=message[:300],
                        response_fields=sorted(response_data),
                        api_success=response.status == 200 and type(code) in (int, str) and str(code) == '0')
            # 不保存服务可能回显的认证失败正文；仅保存脱敏错误元信息。
            if not meta['api_success']:
                response_data = None
        except Exception as exc:
            meta['error_type'] = type(exc).__name__
            if isinstance(exc, QueryError):
                meta['error'] = str(exc)
            elif isinstance(exc, ssl.SSLCertVerificationError):
                meta['error'] = 'HTTPS证书校验失败'
            elif isinstance(exc, (TimeoutError, socket.timeout)):
                meta['error'] = '网络连接或读取超时；未自动重试'
            else:
                meta['error'] = '连接或响应处理失败；未记录原始异常以避免泄露请求信息'
        finally:
            connection.close()
        return meta, response_data


def validate_users(payload):
    data = payload.get('data') if isinstance(payload, dict) else None
    if not isinstance(data, dict) or not isinstance(data.get('Users'), list):
        raise QueryError('用户响应缺少data.Users数组')
    users = data['Users']
    if type(data.get('Total')) is not int or data['Total'] != len(users):
        raise QueryError('Total不是整数或与Users实际长度不一致，停止后续群查询')
    if not all(isinstance(user, dict) for user in users):
        raise QueryError('Users中出现非对象元素')
    return users


def group_coverage(requested_ids, batches):
    """缺失、重复或格式异常不能当成用户没有群。"""
    expected = set(requested_ids)
    observations = collections.defaultdict(list)
    issues = []
    for batch in batches:
        response = batch.get('response')
        if not batch['request'].get('api_success') or not isinstance(response, dict):
            issues.append(f"第{batch['batch_number']}批API失败")
            continue
        data = response.get('data')
        if not isinstance(data, list):
            issues.append(f"第{batch['batch_number']}批data不是数组")
            continue
        batch_ids = set(batch['requested_user_ids'])
        for item in data:
            if not isinstance(item, dict) or item.get('userId') not in batch_ids:
                issues.append(f"第{batch['batch_number']}批出现非对象或非本批用户")
                continue
            observations[item['userId']].append(item)
    memberships = {}
    incomplete = []
    for uid in requested_ids:
        rows = observations.get(uid, [])
        if len(rows) != 1:
            incomplete.append(uid)
            continue
        groups = rows[0].get('groupInfoVOList')
        if not isinstance(groups, list) or not all(isinstance(g, dict) for g in groups):
            incomplete.append(uid)
            continue
        memberships[uid] = groups
    groups_by_id = {}
    missing_group_id_rows = 0
    duplicate_membership_rows = 0
    group_conflicts = []
    for uid, groups in memberships.items():
        seen = set()
        for group in groups:
            gid = group.get('groupId')
            if not isinstance(gid, str) or not gid:
                missing_group_id_rows += 1
                continue
            if gid in seen:
                duplicate_membership_rows += 1
            seen.add(gid)
            if gid not in groups_by_id:
                groups_by_id[gid] = {'group': group, 'user_ids': []}
            elif any(groups_by_id[gid]['group'].get(k) != group.get(k)
                     for k in ('groupName', 'groupCode', 'groupType')):
                group_conflicts.append(gid)
            if uid not in groups_by_id[gid]['user_ids']:
                groups_by_id[gid]['user_ids'].append(uid)
    summary = {
        'requested_users': len(expected), 'covered_users': len(memberships),
        'missing_or_invalid_users': len(incomplete),
        'users_with_groups': sum(bool(g) for g in memberships.values()),
        'users_with_zero_groups': sum(not g for g in memberships.values()),
        'membership_rows': sum(len(g) for g in memberships.values()),
        'unique_groups_with_id': len(groups_by_id),
        'missing_group_id_rows': missing_group_id_rows,
        'duplicate_membership_rows': duplicate_membership_rows,
        'groups_with_conflicting_metadata': len(set(group_conflicts)),
        'empty_group_code_rows': sum(g.get('groupCode') in ('', None)
                                     for groups in memberships.values() for g in groups),
        'all_users_covered': len(memberships) == len(expected) and not issues,
        'issues': issues,
    }
    return summary, memberships, groups_by_id, incomplete


def write_report(path, result):
    esc = lambda value: html.escape('' if value is None else str(value))
    users = result.get('users', [])
    labels = {u.get('NickID'): u.get('NickName', '') for u in users}
    memberships = result.get('memberships', {})
    summary = result.get('group_summary')
    parts = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             '<title>QTrade用户及QT群查询报告</title><style>',
             'body{max-width:1400px;margin:28px auto;padding:0 24px;color:#172b3a;font:15px/1.65 "Microsoft YaHei",sans-serif}',
             'h1{font-size:27px}h2{margin-top:32px}table{border-collapse:collapse;width:100%;margin:12px 0 22px}',
             'th,td{border:1px solid #cad4dd;padding:8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}',
             'th{background:#edf2f6}tr:nth-child(even){background:#f8fafb}.note{color:#516272}code{overflow-wrap:anywhere}',
             'details{border:1px solid #d1dbe2;padding:10px 14px;margin:10px 0}summary{cursor:pointer;font-weight:bold}',
             '@media print{body{max-width:none;margin:0;padding:0;font-size:10pt}details{break-inside:auto}th{display:table-cell}}',
             '</style><h1>QTrade 用户及 QT 群查询报告</h1>',
             f"<p>环境：{esc(result['environment'])}　生成时间：{esc(result['finished_at'])}</p>",
             f"<p>结果：<strong>{esc(result['status'])}</strong>。机构用户 {len(users)} 人。</p>",
             '<p class="note">本报告包含机构用户及群信息，仅供授权范围内使用。没有包含密钥、FIX密码或请求签名。接口返回QT用户，不额外按交易员业务角色筛选。</p>']
    if result.get('user_filter'):
        parts.append('<p>用户查询条件：<code>'+esc(json.dumps(result['user_filter'],ensure_ascii=False))+'</code></p>')
    if result.get('errors'):
        parts.append('<h2>未完成项</h2><ul>' + ''.join(f'<li>{esc(e)}</li>' for e in result['errors']) + '</ul>')
    if summary:
        parts.append('<h2>群查询覆盖与汇总</h2><table><tr><th>指标</th><th>结果</th></tr>')
        names = {'requested_users':'请求用户','covered_users':'有效返回用户',
                 'missing_or_invalid_users':'缺失或异常用户','users_with_groups':'有群用户',
                 'users_with_zero_groups':'明确返回空群列表用户','membership_rows':'用户与群关系条数',
                 'unique_groups_with_id':'按groupId去重群数','missing_group_id_rows':'缺失groupId关系数',
                 'duplicate_membership_rows':'同一用户重复群关系数',
                 'groups_with_conflicting_metadata':'同一groupId元信息不一致群数',
                 'empty_group_code_rows':'群号为空的关系数','all_users_covered':'用户是否全部覆盖'}
        parts.extend(f'<tr><td>{esc(label)}</td><td>{esc(summary[key])}</td></tr>' for key,label in names.items())
        parts.append('</table><p class="note">群数按groupId去重；groupCode可能为空，不能作为必填主键。覆盖范围为此次机构用户所在群，不代表机构拥有的全部群，也不包含其他机构群成员的完整名单。</p>')
    parts.append('<h2>查询请求核对</h2><table><tr><th>查询</th><th>HTTP</th><th>业务码</th><th>状态</th><th>返回用户数</th></tr>')
    requests=[]
    if result.get('user_request'):
        requests.append(('机构用户',result['user_request'],len(users)))
    for batch in result.get('group_batches',[]):
        data=(batch.get('response') or {}).get('data')
        requests.append((f"QT群第{batch['batch_number']}批（请求{len(batch['requested_user_ids'])}人）",batch['request'],len(data) if isinstance(data,list) else '未知'))
    parts.extend('<tr>'+''.join(f'<td>{esc(x)}</td>' for x in (name,meta.get('http_status'),meta.get('business_code'),meta.get('business_message',meta.get('error','')),count))+'</tr>' for name,meta,count in requests)
    parts.append('</table><h2>用户列表及群数量</h2><table><tr><th>姓名</th><th>部门</th><th>机构</th><th>信用代码</th><th>NickID</th><th>OwnQtNO</th><th>QNo</th><th>群数量</th></tr>')
    for user in users:
        uid=user.get('NickID')
        count=len(memberships[uid]) if uid in memberships else ('未查询' if summary is None else '未知/未完整返回')
        values=[user.get(k) for k in ('NickName','UserDepartmt','InstiFullName','OrgID','NickID','OwnQtNO','QNo')]+[count]
        parts.append('<tr>'+''.join(f'<td>{esc(v)}</td>' for v in values)+'</tr>')
    parts.append('</table>')
    if summary:
        parts.append('<h2>每位用户所在QT群</h2>')
        for uid in result.get('requested_user_ids',[]):
            groups=memberships.get(uid)
            label=f"{labels.get(uid, '')}　{uid}　" + (f'{len(groups)}个群' if groups is not None else '查询未完成')
            parts.append(f'<details open><summary>{esc(label)}</summary>')
            if groups is None:
                parts.append('<p>未取得唯一且有效的返回项，不能视为没有群。</p>')
            elif not groups:
                parts.append('<p>接口明确返回空群列表。</p>')
            else:
                parts.append('<table><tr><th>群名</th><th>groupId</th><th>群号groupCode</th><th>群类型</th></tr>')
                for group in groups:
                    parts.append('<tr>'+''.join(f'<td>{esc(group.get(k))}</td>' for k in ('groupName','groupId','groupCode','groupType'))+'</tr>')
                parts.append('</table>')
            parts.append('</details>')
        parts.append('<h2>按群汇总本次机构用户</h2><table><tr><th>群名</th><th>groupId</th><th>群号</th><th>本次机构用户数</th><th>本次机构用户</th></tr>')
        for gid, record in result.get('groups_by_id',{}).items():
            group=record['group']
            values=[group.get('groupName'),gid,group.get('groupCode'),len(record['user_ids']), '；'.join(labels.get(uid) or uid for uid in record['user_ids'])]
            parts.append('<tr>'+''.join(f'<td>{esc(v)}</td>' for v in values)+'</tr>')
        parts.append('</table>')
    parts.append('<h2>接口与范围</h2><p>用户查询：POST '+USER_PATH+'；群查询：POST '+GROUP_PATH+'</p>')
    parts.append('<p>采用HTTPS证书验证、毫秒时间戳和文档MD5签名；请求最多20用户一批，串行且间隔至少0.55秒。无FIX连接、无交易写入、无自动重试。数据按各批请求时间取得，不是原子快照。</p>')
    parts.append('<p>来源：本机《二级-用户信息查询【Https】V1.0.3.xls》与《拉取用户QT群信息列表V1.1.0.docx》。后者说明2025-12-15以后新建/新加入的QT群，群号可能为空。</p></html>')
    path.write_text('\n'.join(parts),encoding='utf-8')


def run(args, key):
    client=Client(args.environment,args.app_id,key,args.interval,args.timeout)
    result={'started_at':now(),'environment':args.environment,'app_id':args.app_id,
            'command':args.command,'users':[],'errors':[],'group_batches':[],'status':'未完成'}
    users=[]
    ids=[]
    if args.command in ('users','all'):
        body={'MsgType':'U48','InquireType':5}
        if args.org_id:
            body={'MsgType':'U48','InquireType':1,'OrgID':args.org_id}
        elif args.org_name:
            body={'MsgType':'U48','InquireType':1,'InstiFullName':args.org_name}
        result['user_filter']=body
        meta,payload=client.post(USER_PATH,body,'code')
        result['user_request']=meta
        if meta['api_success']:
            try:
                users=validate_users(payload)
                if args.org_id and any(u.get('OrgID') != args.org_id for u in users):
                    raise QueryError('返回机构信用代码与指定条件不一致，停止群查询')
                if args.org_name and any(u.get('InstiFullName') != args.org_name for u in users):
                    raise QueryError('返回机构名称与指定条件不一致，停止群查询')
                result['users']=users
                result['reported_total']=payload['data']['Total']
            except QueryError as exc:
                result['errors'].append(str(exc))
        else:
            result['errors'].append('用户查询API失败：'+str(meta.get('business_code'))+' '+meta.get('business_message',meta.get('error','')))
    elif args.users_json:
        saved=json.loads(Path(args.users_json).read_text(encoding='utf-8'))
        if isinstance(saved,dict) and isinstance(saved.get('users'),list):
            if saved.get('environment') != args.environment or saved.get('app_id') != args.app_id:
                raise QueryError('导入用户结果的环境/appid不匹配')
            if not saved.get('user_request',{}).get('api_success'):
                raise QueryError('导入文件没有成功的用户查询证据')
            users=saved['users']
            if saved.get('reported_total') != len(users) or not all(isinstance(u,dict) for u in users):
                raise QueryError('导入文件用户列表格式或总数不一致')
        else:
            if not isinstance(saved,dict) or str(saved.get('code')) != '0':
                raise QueryError('导入文件不是成功的用户查询响应')
            users=validate_users(saved)
        result['users']=users
    if args.command in ('groups','all') and not result['errors']:
        ids=args.user_id or [u.get('NickID') for u in users]
        if not all(isinstance(uid,str) and uid.strip() for uid in ids):
            result['errors'].append('存在空NickID/userId，不能完整查询全部用户')
        elif len(ids)!=len(set(ids)):
            result['errors'].append('存在重复NickID/userId，停止查询以避免错误统计')
        else:
            result['requested_user_ids']=ids
            for offset in range(0,len(ids),20):
                batch_ids=ids[offset:offset+20]
                meta,payload=client.post(GROUP_PATH,{'userIds':batch_ids},'retcode')
                result['group_batches'].append({'batch_number':offset//20+1,
                                               'requested_user_ids':batch_ids,'request':meta,'response':payload})
                print(f'群查询批次 {offset//20+1}：HTTP {meta.get("http_status")}，业务码 {meta.get("business_code")}，请求 {len(batch_ids)} 人')
                if str(meta.get('business_code')) in ('1001','1007','1008'):
                    result['errors'].append('群接口认证/权限失败，停止后续批次')
                    break
            summary,memberships,groups_by_id,incomplete=group_coverage(ids,result['group_batches'])
            result.update(group_summary=summary,memberships=memberships,groups_by_id=groups_by_id,
                          incomplete_user_ids=incomplete)
            if not summary['all_users_covered']:
                result['errors'].append('群查询未完整覆盖全部用户；缺失项不是空群列表')
    result['finished_at']=now()
    result['status']='完成' if not result['errors'] else '未完成'
    if not result['errors'] and (result.get('group_summary',{}).get('missing_group_id_rows') or result.get('group_summary',{}).get('groups_with_conflicting_metadata')):
        result['status']='已覆盖用户，但群去重或元信息需复核'
    out=Path(args.output_dir)
    out.mkdir(parents=True,exist_ok=True)
    result_text=json.dumps(result,ensure_ascii=False,indent=2)
    if key in result_text:
        raise QueryError('检测到凭据回显，拒绝保存结果')
    (out/'qtrade_results.json').write_text(result_text+'\n',encoding='utf-8')
    write_report(out/'QTrade用户及QT群报告.html',result)
    print(json.dumps({'status':result['status'],'users':len(result['users']),
                      'groups':result.get('group_summary'),'output_dir':str(out.resolve())},ensure_ascii=False))
    return 0 if result['status']=='完成' else 2


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=('users','groups','all'),help='用户查询、群查询或两者串联')
    parser.add_argument('--environment',required=True,choices=tuple(HOSTS))
    parser.add_argument('--app-id',default=None)
    scope=parser.add_mutually_exclusive_group()
    scope.add_argument('--org-id',help='统一社会信用代码，用户查询使用类型1')
    scope.add_argument('--org-name',help='机构全称，用户查询使用类型1；两者不填则类型5本机构')
    group_source=parser.add_mutually_exclusive_group()
    group_source.add_argument('--user-id',action='append',help='仅groups：可重复传入用户NickID')
    group_source.add_argument('--users-json',help='仅groups：读取先前用户查询结果')
    parser.add_argument('--output-dir',default='qtrade-output-'+dt.datetime.now(TZ).strftime('%Y%m%d-%H%M%S-%f'))
    parser.add_argument('--interval',type=float,default=0.6,help='请求间隔秒数，下限0.55')
    parser.add_argument('--timeout',type=float,default=25)
    args=parser.parse_args(argv)
    prefix='QTRADE_'+args.environment.upper()
    args.app_id=args.app_id or os.environ.get(prefix+'_APP_ID') or os.environ.get('QTRADE_APP_ID','')
    if args.command=='groups' and not (args.user_id or args.users_json):
        parser.error('groups需要--user-id或--users-json')
    if args.command!='groups' and (args.user_id or args.users_json):
        parser.error('--user-id和--users-json仅用于groups')
    if args.command=='groups' and (args.org_id or args.org_name):
        parser.error('groups通过用户ID查询，不使用机构筛选参数')
    if args.timeout<=0:
        parser.error('timeout必须大于0')
    try:
        key=os.environ.get(prefix+'_APP_KEY') or os.environ.get('QTRADE_APP_KEY')
        if not key:
            if not sys.stdin.isatty():
                raise QueryError('无交互终端：请通过当前进程环境提供'+prefix+'_APP_KEY')
            key=getpass.getpass('请输入'+args.environment+' HTTPS KEY（输入不回显）：')
        key=key.strip()
        return run(args,key)
    except (QueryError,OSError,ValueError) as exc:
        # 不打印任意异常原文，避免JSON/文件异常包含业务或凭据信息。
        print('执行失败：'+(str(exc) if isinstance(exc,QueryError) else type(exc).__name__),file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
