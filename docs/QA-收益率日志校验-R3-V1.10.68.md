# V1.10.68：收益率日志校验R3修正

仅更新增量Python测试工具，不更新服务代码、配置、数据库或前端，不需重启服务。前序交付V1.10.67（163 UID1321041520），收益率业务修复仍为V1.10.66。V67本方回显修复需独立回归，标题问题未改。

## 原因与修正

旧脚本要求Cal请求日志携带originRequestId，实际后台算价日志可能没有。改为支持两种证据：原有明确originRequestId；或同一线程、同callId的Cal请求/应答，随后出现带requestId或quoteId的PRICE_CALCULATION READY记录。后者依据现有同步调用及完成日志，不按时间接近或仅券码相同猜测。

仍核对原create缺yieldType、Parser来源、成功回执与同quoteId的READY输出、收益率口径、CalType、输入收益率，以及原输入存在的交易日/清算速度。有Cal应答时还核对成功码、净价/全价与推送一致。只支持单条create场景；批量请求明确拒绝，不只验证第一条。

CACHE_HIT可证实缓存命中和报价输出，但不能凭空证明原始Cal调用。本段缺少缓存来源证据时报告INCOMPLETE；不会要求它必须新增一次Cal请求。与其他线程交错、线程复用、错误callId、重复拼接等均有负例。

## 运行

Python3标准库，无C#、pip或新增服务依赖。替换同路径tools/parser_compensation/verify_yield_basis.py即可；服务基线保持QA现状。

```bash
python3 tools/parser_compensation/verify_yield_basis.py --self-test
python3 tools/parser_compensation/verify_yield_basis.py --log QuoteSvr.log --request-id 实际请求号 --basis 2 --output yield-live.json
```

非含权缺省使用--basis 1。输入必须为同一QuoteSvr进程、未重复拼接的日志，保留线程、callId、Cal请求/应答、PRICE_CALCULATION完成行、create及推送正文。UTF-8为默认，其他编码使用--encoding。不要手补上游yieldType或伪造日志关联字段。

- 退出0 / PASS：脚本覆盖的证据通过；uiVerified仍为false，不代表客户端验收。
- 退出1 / FAIL：校验不符或输入无效，查看reason。
- 退出2 / INCOMPLETE：报价输出已验证，但Cal关联或缓存来源证据不足；不是业务失败，也不是全链路通过。

现有--components及--with-pg入口未修改，仍使用Java8/Maven离线依赖，PG只允许本机隔离库。此次仅改日志校验，未重跑Java或PG服务回归。

## 实际验证与待验

本机19项Python自测和3项命令行退出码/结果核对通过；每项用例代码含目的、输入、预期。输入是按源码日志格式构造的合成链，不冒充QA原件。QA13:12原始链路已通过UID1321041522补取，收到后再原值回放；本包为工具候选，真实日志复核未完成。

QA请回传原始14行并补同线程算价完成行，运行上述命令。非含权缺省补1/CalType4及客户端页面仍待验。13:13“ofr 148703.SZ 2 2kw”解析为空价需单独核对Parser价格识别，不宜把该原文直接认定为用户有意无价。
