# V1.10.0 配置补充：ATSConfig.ini与GW

这是已发送V1.10.0（UID1321041298）的文档补充，不覆盖或重新命名原包。原说明写了共享ATS自动注册，但漏写GW RequestService要求；本机GW此前已有新服务配置，474项接口检查不代表QA已配置。本次不修改QA环境。

## 1. 共享ATS配置

生效位置是各进程ATS_ROOT指向的`$ATS_ROOT/control/ATSConfig.ini`。按本地可见基础库ATSROOTConfig源码，配置在类初始化时读取；不能只改一个没有被进程使用的副本。若GW独立部署或使用另一ATS_ROOT，它的共享配置也必须包含新条目。

V1.10.0的Jenkins postCommands执行`deployment/register-service.py`，从Salt渲染后的`control/FiccBaseSvr/deployment.ini`读取地址，新增SERVER.FiccBaseSvr条目。脚本复制现有SERVER.BaseSvr的注册机制参数，只替换前缀、Name、ServiceName和Host，原BaseSvr保留。QA默认Host为10.130.21.53:18687；端口变更应修改Salt参数ServicePort，不是手工补example。

新增项的关键值如下；其余RegType/RegisterEnable/LBFactor/RegisterServerList等保持QA现有注册机制，不能照抄本机REGISTER.Local：

```ini
SERVER.FiccBaseSvr.Name=FiccBaseSvr
SERVER.FiccBaseSvr.ServiceName=FiccBaseSvr
SERVER.FiccBaseSvr.Host=10.130.21.53:18687
```

不同机器不共享同一control目录时，部署自动化必须在每个消费者使用的共享配置中生成相同服务条目。当前register-service.py只更新运行它的那一份ATS配置，不自动远程同步。

## 2. GW请求服务列表

文件：**GW实际工作目录下`config/spring-ceda-client.xml`**，通常为`$ATS_ROOT/stc/GW/config/spring-ceda-client.xml`；以QA启动脚本实际工作目录为准。

在`bean id="proxy"`的`RequestService`逗号列表中**追加FiccBaseSvr**，保留全部现有服务，不把BaseSvr改名。下面是最小示意，不能拿它覆盖QA完整列表：

```xml
<!-- 原列表若为BaseSvr,QuoteSvr,NotificationSvr，则改为： -->
<property name="RequestService"
          value="BaseSvr,QuoteSvr,NotificationSvr,FiccBaseSvr" />
```

原因：本地可见GW源码CedaProxy.setRequestService设置CedaApi.requestService，主节点initNodeClientWrapper据此创建各后端连接。仅在ZK注册新服务或只写ATS条目，不能替代这份列表。

- `SessionService`仍为LoginSvr。
- FiccBaseSvr目前只有请求响应`ficc.reference.sync`，不需要新增Subscribes项；原Base/报价/提醒订阅保留。
- 如果QA启用了`nodeFilePath`及`node_server_*.xml`，子节点使用自己的Servers列表，不能仅改主节点RequestService。需给实际使用的节点追加下面的Server块，保留所有原服务和节点定义：

```xml
<Server>
  <ServerName>FiccBaseSvr</ServerName>
  <RequestTopics><Topic>ficc.reference.sync</Topic></RequestTopics>
  <SubscribeTopics />
</Server>
```

本机未启用该子节点配置，不能声称已经验证QA多节点路径。请QA核实实际GW版本和节点配置。

**交付缺口说明：V1.10.0的注册脚本不修改GW XML。** 请在QA现有GW Jenkins/Salt配置源中加入上述条目，使部署自动生成；不要只改运行目录导致下次部署丢失。QA实际GW模板尚未回传，不能宣称本包已经自动更新GW。请回传模板路径/最终diff，便于本地补齐同源部署配置。

## 3. 配套路由及执行顺序

1. 部署自动生成各进程实际使用的ATS条目和GW请求列表；保留原STC BaseSvr。
2. 启动FiccBaseSvr，确认REFERENCE READY和实际端口监听。
3. 在安排好的测试窗口重启GW，加载新的Spring/ATS配置；现有客户端需重连。不要假设RequestService或ATS静态缓存会自动热更新。
4. QuoteSvr/NotificationSvr使用已发Common及`base.serverKey=SERVER.FiccBaseSvr`并重启；客户端同事设置FICC专用`Ficc.BaseService=FiccBaseSvr`。原STC宿主BaseSvr保持。
5. 经GW登录后请求服务FiccBaseSvr、主题ficc.reference.sync，参数`{"PageNum":1,"PageSize":10}`，应Code=0000、ReferenceState=READY；再查QuoteSvr的ficc.base.get，核对Notification资料READY。还要复核旧BaseSvr请求正常，确认两服务并存。

请QA回传生效文件路径、GW请求列表/节点配置差异及真实接口结果（不要回传共享配置中的密码）。本补充不代表QA部署或客户端页面验收已完成。
