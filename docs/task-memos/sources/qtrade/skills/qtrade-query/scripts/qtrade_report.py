#!/usr/bin/env python3
"""离线生成QTrade群成员视图和QT号/NickID映射；不发网络请求。"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
import sys

from qtrade_query import QueryError, group_coverage


def load_result(path):
    data=json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data,dict) or data.get('environment') not in ('production','prl'):
        raise QueryError('输入不是带环境信息的qtrade_results.json')
    users=data.get('users')
    if not isinstance(users,list) or not all(isinstance(u,dict) for u in users):
        raise QueryError('用户列表格式错误')
    if data.get('user_request'):
        if not data['user_request'].get('api_success') or data.get('reported_total')!=len(users):
            raise QueryError('用户查询未成功或总数不一致')
    elif users:
        raise QueryError('非空用户目录缺少成功查询证据')
    ids=[u.get('NickID') for u in users]
    if any(not isinstance(uid,str) or not uid for uid in ids) or len(set(ids))!=len(ids):
        raise QueryError('存在空或重复NickID，不能建立映射')
    return data


def user_directory(base, supplement=None):
    extras={}
    if supplement:
        if (base.get('environment'),base.get('app_id'))!=(supplement.get('environment'),supplement.get('app_id')):
            raise QueryError('补充目录的环境或appid不匹配')
        extras={u['NickID']:u for u in supplement['users']}
    rows=[]
    by_qt={}
    missing=[]
    for user in base['users']:
        uid=user['NickID']
        other=extras.get(uid,{})
        if other:
            for field in ('NickName','OrgID'):
                if user.get(field) and other.get(field) and user[field]!=other[field]:
                    raise QueryError('同一NickID的姓名或机构代码冲突，拒绝合并')
        candidates=[(user.get('QNo'),'primary.QNo'),(user.get('OwnQtNO'),'primary.OwnQtNO'),
                    (other.get('QNo'),'supplement.QNo'),(other.get('OwnQtNO'),'supplement.OwnQtNO')]
        candidates=[(value,source) for value,source in candidates if value not in (None,'')]
        if any(not isinstance(value,str) for value,_ in candidates):
            raise QueryError('QT号不是字符串，拒绝隐式转换')
        if len({value for value,_ in candidates})>1:
            raise QueryError('同一NickID对应多个不同QT号，拒绝合并')
        qt,origin=candidates[0] if candidates else (None,None)
        if qt and qt in by_qt:
            raise QueryError('不同NickID对应同一QT号，拒绝构造非唯一索引')
        row={'name':user.get('NickName'),'department':user.get('UserDepartmt'),
             'nick_id':uid,'qt_no':qt,'qt_no_source':origin,
             'QNo':user.get('QNo'),'OwnQtNO':user.get('OwnQtNO'),
             'organization':user.get('InstiFullName'),'org_id':user.get('OrgID')}
        rows.append(row)
        if qt:
            by_qt[qt]=row
        else:
            missing.append(uid)
    rows.sort(key=lambda row:(row['department'] or '',row['name'] or '',row['nick_id']))
    return {'environment':base['environment'],'app_id':base.get('app_id'),
            'source_time':base.get('finished_at'),'supplement_time':supplement.get('finished_at') if supplement else None,
            'user_count':len(rows),'missing_qt_no_count':len(missing),'users':rows,
            'by_nick_id':{row['nick_id']:row for row in rows},'by_qt_no':by_qt,
            'missing_qt_no_user_ids':missing,
            'scope':'仅当前目录用户。FIX18058对照NickID；18004本方账号不能直接与同条18058配为一人。'}


def write_json(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def esc(value):
    return html.escape('' if value is None else str(value),quote=True)


def start(title,subtitle):
    return ['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
            '<title>'+esc(title)+'</title><style>',
            'body{max-width:1450px;margin:30px auto;padding:0 22px;color:#183449;font:14px/1.7 "Microsoft YaHei",sans-serif}h1{font-size:27px}table{border-collapse:collapse;width:100%;margin-top:16px}th,td{padding:10px;border:1px solid #cedbe5;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#eaf2f7}tbody tr:nth-child(even){background:#f8fafc}input{font:inherit;padding:10px;width:min(600px,100%);border:1px solid #9aafbd;border-radius:5px}.note{color:#546d7d}.members{display:flex;gap:8px;flex-wrap:wrap}.member{background:#eff4f8;padding:5px 9px;border-radius:4px;display:inline-flex;flex-direction:column}.member small{color:#546d7d}code{font-size:12px;overflow-wrap:anywhere}thead{display:table-header-group}@media print{input{display:none}tr{break-inside:avoid}body{font-size:10pt;margin:0}}',
            '</style></head><body><h1>'+esc(title)+'</h1><p class="note">'+esc(subtitle)+'</p>',
            '<label>搜索 <input id="filter" type="search" placeholder="群名、姓名、部门、QT号或ID"></label><p id="count" aria-live="polite"></p>']


def end():
    return '''<script>const rows=[...document.querySelectorAll('tbody tr')],input=document.getElementById('filter');function filter(){const q=input.value.trim().toLowerCase();let n=0;for(const r of rows){r.hidden=!!q&&!r.textContent.toLowerCase().includes(q);if(!r.hidden)n++;}document.getElementById('count').textContent='显示 '+n+' / '+rows.length+' 行';}input.addEventListener('input',filter);filter();</script></body></html>'''


def mapping_report(out,directory):
    write_json(out/'qtrade_user_mapping.json',directory)
    subtitle=f"环境 {directory['environment']}；用户 {directory['user_count']}；缺失QT号 {directory['missing_qt_no_count']}；快照 {directory['source_time']}；补充目录 {directory['supplement_time'] or '无'}"
    parts=start('QT号与NickID映射',subtitle)
    parts.append('<p>消息18058 / InterloNickID可按NickID查目录；18004 / OwnQtNO是本方账号，两者可能属于不同用户。目录中的QT号来自QNo或OwnQtNO，不是解密所得。</p>')
    parts.append('<table><thead><tr><th>姓名</th><th>部门</th><th>QT号</th><th>NickID</th><th>QT号来源</th><th>机构</th></tr></thead><tbody>')
    for row in directory['users']:
        values=[row['name'],row['department'],row['qt_no'] or '未提供',row['nick_id'],row['qt_no_source'],row['organization']]
        parts.append('<tr>'+''.join('<td>'+esc(value)+'</td>' for value in values)+'</tr>')
    parts.append('</tbody></table>'+end())
    (out/'qtrade_user_mapping.html').write_text('\n'.join(parts),encoding='utf-8')


def groups_report(out,base,directory):
    requested=base.get('requested_user_ids')
    if not isinstance(requested,list) or len(requested)!=len(set(requested)):
        raise QueryError('没有有效的群查询请求用户列表')
    summary,memberships,groups,incomplete=group_coverage(requested,base.get('group_batches',[]))
    directory_index=directory['by_nick_id']
    records=[]
    for gid,item in groups.items():
        people=[directory_index.get(uid,{'nick_id':uid,'name':None,'department':None,'qt_no':None}) for uid in item['user_ids']]
        people.sort(key=lambda p:(p.get('department') or '',p.get('name') or '',p['nick_id']))
        records.append({**item['group'],'groupId':gid,'institution_member_count':len(people),'members':people})
    records.sort(key=lambda group:(-group['institution_member_count'],group.get('groupName') or '',group['groupId']))
    result={'environment':base['environment'],'source_time':base.get('finished_at'),
            'directory_supplement_time':directory['supplement_time'],'summary':summary,
            'groups':records,'incomplete_user_ids':incomplete,
            'users_with_zero_groups':[directory_index.get(uid,{'nick_id':uid}) for uid,g in memberships.items() if not g],
            'scope':'仅本次请求用户在群名单，不是全群全部成员；各批次不是原子快照。'}
    write_json(out/'qtrade_group_members.json',result)
    subtitle=f"环境 {base['environment']}；群 {len(records)}；关系 {summary['membership_rows']}；覆盖 {summary['covered_users']}/{summary['requested_users']}人；缺失/异常 {summary['missing_or_invalid_users']}人；快照 {base.get('finished_at')}；QT号补充 {directory['supplement_time'] or '无'}"
    parts=start('QT群维度人员清单',subtitle)
    parts.append('<p>每群列出本次查询范围的人员、部门及QT号，不是全群所有机构的完整成员名单。群按groupId去重，groupCode允许为空。没有返回的用户不能记为没有群。</p>')
    if summary['issues'] or summary['missing_group_id_rows'] or summary['groups_with_conflicting_metadata']:
        parts.append('<p><strong>存在未完成或冲突项：</strong>'+esc(json.dumps(summary,ensure_ascii=False))+'</p>')
    parts.append('<table><thead><tr><th>QT群 / 群号 / groupId</th><th>本次范围人数</th><th>人员（姓名、部门、QT号、NickID）</th></tr></thead><tbody>')
    for group in records:
        parts.append('<tr><td><strong>'+esc(group.get('groupName'))+'</strong><br>群号 '+esc(group.get('groupCode') or '未提供')+'<br><code>'+esc(group['groupId'])+'</code></td><td>'+str(group['institution_member_count'])+'</td><td><div class="members">')
        for member in group['members']:
            parts.append('<span class="member"><b>'+esc(member.get('name') or '姓名未提供')+'</b><small>'+esc(member.get('department'))+'</small><span>QT '+esc(member.get('qt_no') or '未提供')+'</span><code>'+esc(member['nick_id'])+'</code></span>')
        parts.append('</div></td></tr>')
    parts.append('</tbody></table><p>明确返回空群列表人数：'+str(summary['users_with_zero_groups'])+'；未覆盖人数：'+str(summary['missing_or_invalid_users'])+'。</p>'+end())
    (out/'qtrade_group_members.html').write_text('\n'.join(parts),encoding='utf-8')
    return summary


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',required=True)
    p.add_argument('--own-users',help='同环境同appid补充用户目录；按NickID精确连接')
    p.add_argument('--view',choices=('mapping','groups','all'),required=True)
    p.add_argument('--output-dir',required=True)
    args=p.parse_args(argv)
    try:
        base=load_result(args.input)
        supplement=load_result(args.own_users) if args.own_users else None
        directory=user_directory(base,supplement)
        out=Path(args.output_dir)
        out.mkdir(parents=True,exist_ok=True)
        status=0
        summary=None
        if args.view in ('mapping','all'):
            mapping_report(out,directory)
            if directory['missing_qt_no_count']:
                status=2
        if args.view in ('groups','all'):
            summary=groups_report(out,base,directory)
            if not summary['all_users_covered'] or summary['missing_group_id_rows'] or summary['groups_with_conflicting_metadata']:
                status=2
        print(json.dumps({'complete':status==0,'users':directory['user_count'],
                          'missing_qt_no':directory['missing_qt_no_count'],'groups':summary,
                          'output_dir':str(out.resolve())},ensure_ascii=False))
        return status
    except (QueryError,OSError,ValueError) as exc:
        print('报告生成失败：'+(str(exc) if isinstance(exc,QueryError) else type(exc).__name__),file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
