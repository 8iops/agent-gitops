# 跨仓库 code tree

过去 7 天合并的 PR，最新在上，时间为 UTC。◆ 是合并，缩进的分支是它引用的其他仓库的 PR 或 Issue。
只含公开仓库。由 [code_tree.py](https://github.com/8iops/agent-gitops/blob/main/operations/progress/code_tree.py) 自动生成，请不要手改。

更新于 2027-01-02T12:29:14Z，读取 63 个仓库，合并 905 个 PR。

```text
2027-01-02
12:20 ◆ 8iops/agent-gitops#2195 Check briefly before merge and test once after it
12:07 ◆ 8iops/agent-gitops#2192 Define the development environment once and run it on two providers
12:01 ◆ 8iops/agent-gitops#2190 Add a read-only symbol lookup service for agents
11:54 ◆ re8ch/service-backend#6243 Restore the daily PostgreSQL backup on r640
11:46 ◆ siren-observer/observability-gitops#485 Alert when the last full PostgreSQL backup is too old
      └─ re8ch/service-backend#6242
10:53 ◆ siren-observer/observability-gitops#483 Record whole-machine node CPU and alert on saturation
00:59 ◆ re8ch/service-backend#6240 Retire the central coordinator and keep the board sync
00:35 ◆ biziops/identity-gitops#802 Run the issuer that shortens sign-in
00:35 ◆ re8ch/service-backend#6238 Let the 8i Centurions work in service-backend (#6237)
00:32 ◆ biziops/identity-gitops#801 Take consecutive sign-in steps on the server
      └─ re8ch/service-backend#3816
00:08 ◆ re8ch/service-backend#6236 fix(releases): drop the populated Secret placeholder from the doubao bootstrap profile
00:08 ◆ 8iops/agent-gitops#2187 fix(site): 改版后回访者不再看到旧样式
2027-01-01
23:58 ◆ re8ch/service-backend#6233 Release changed main-domain contracts automatically after merge (#6232)
23:58 ◆ 8iops/agent-gitops#2185 Release the 8i runtime with the chat view
23:50 ◆ biziops/identity-gitops#799 bzops.net：刷新和切换语言后立即显示原页面 (#797)
23:48 ◆ 8iops/agent-gitops#2184 fix(site): 导航栏里的 8i 标志完整显示
23:47 ◆ re8ch/service-backend#6235 Run release dry-runs with bounded parallelism (#6234)
23:43 ◆ biziops/identity-gitops#798 bzops.net：点击和登录要顺畅，并连到 User Hub (#797)
23:36 ◆ 8iops/agent-gitops#2181 feat(site): 8i.fyi 统一为安装、蜂巢、对话三个入口
23:35 ◆ biziops/bifurcate#42 补一个最小的开源计费服务 (#41)
23:32 ◆ re8ch/service-backend#6231 Remove the ConfigMap create grant that blocks agent-runtime-reconcile (#6230)
      └─ 8iops/agent-gitops#2177
23:26 ◆ biziops/bifurcate#40 首页讲清用量结算，新增接口文档 (#39)
23:24 ◆ biziops/identity-gitops#796 bzops.net：自有导航栏资源，按页面指定身份来源或联合登录 (#795)
23:21 ◆ siren-observer/observability-gitops#481 采用 Apache-2.0 许可证 (#480)
      └─ siren-observer/observable-website#202
23:10 ◆ 8iops/agent-gitops#2176 Release the recurring-failure loop to the Centurions (#2174)
23:09 ◆ 8iops/agent-gitops#2178 Reject access changes that stop agent-runtime-reconcile (#2177)
      └─ re8ch/service-backend#6230
22:57 ◆ 8iops/agent-gitops#2175 feat(centurion): turn repeated workflow failures into Issues judged by later runs (#2174)
14:34 ◆ 8iops/agent-gitops#2173 fix(centurion): leave out check runs with an impossible duration
14:26 ◆ 8iops/agent-gitops#2171 fix(centurion): a file inside an app is not a work order (#2170)
14:11 ◆ pillars-infra/network-gitops#710 Use newer product releases
13:36 ◆ 8iops/agent-gitops#2169 Release the Centurions with shared data, Figma boards and quicker Discussions
13:29 ◆ re8ch/service-backend#6229 Align the DNS authority check with the live delegation (#6228)
13:26 ◆ 8iops/agent-gitops#2168 fix(centurion): open a due topic first and read Discussions in parallel
13:23 ◆ re8ch/service-backend#6227 Retire the repository-level persistent runner pool from docs and scripts
13:16 ◆ 8iops/agent-gitops#2166 Release the Centurions with shared data and Figma boards
13:08 ◆ 8iops/agent-gitops#2165 fix(centurion): let an owner reply make the board a Figma diagram needs (#2164)
12:57 ◆ 8iops/agent-gitops#2163 Release shared data: the 8i runtime, then the Centurions
12:46 ◆ 8iops/agent-gitops#2162 Centurions share data and the view behind it
12:41 ◆ 8iops/agent-gitops#2158 Release the newly connected apps to the Centurions (#2156)
12:34 ◆ pillars-infra/among-clusters#233 Return from the fallback to a direct connection without cutting visits (#232)
12:33 ◆ 8iops/agent-gitops#2160 fix(centurion): read Discussions in their own loop (#2159)
12:18 ◆ 8iops/agent-gitops#2157 feat(centurion): open the newly connected apps to owner replies (#2156)
12:18 ◆ pillars-infra/cluster-website#160 Send questions to the site's own inquiry page (#158)
12:17 ◆ pillars-infra/advanced-fabrics-website#42 (+2 repos) Send questions to pilrs.org and load no RE8CH scripts (#41)
12:13 ◆ pillars-infra/cluster-website#159 Take private questions on a page of our own (#158)
12:06 ◆ pillars-infra/cluster-website#157 Show signed-in people their own computers in the live scene (#156)
12:02 ◆ pillars-infra/advanced-fabrics-website#40 (+2 repos) Serve the header and footer from this site
      └─ biziops/brand-assets#123
12:00 ◆ re8ch/service-backend#6225 Split and reproduce tenant image layers so Harbor uploads finish
12:00 ◆ biziops/brand-assets#123 Neutral header and footer for sites of other brands
11:53 ◆ pillars-infra/among-clusters#231 Show owners the live traffic of their own computers (#230)
11:50 ◆ 8iops/agent-gitops#2155 Release the owner's app changes and publishing to the Centurions (#2151)
11:18 ◆ 8iops/agent-gitops#2152 Let owner replies change Notion and HubSpot and publish (#2151)
11:15 ◆ re8ch/service-backend#6218 Remove spent Qianwen Grafana and ToolHive Redis cleanup declarations and grants
      ├─ 8iops/agent-gitops#2140
      └─ siren-observer/observability-gitops#478
11:12 ◆ pillars-infra/cluster-website#155 Leave out a duration the gateway did not record (#152)
11:12 ◆ 8iops/agent-gitops#2150 Release the 8i runtime with pictures in the conversations (#2148)
11:12 ◆ 8iops/agent-gitops#2149 Release the owner's read-only apps to the Centurions (#2144)
11:08 ◆ pillars-infra/cluster-website#154 Show home computers sending requests and how outside requests are handled (#152)
11:02 ◆ 8iops/agent-gitops#2145 Let Centurions read the owner's apps in private replies (#2144)
11:02 ◆ pillars-infra/network-gitops#709 Publish the steps of single requests (#708)
      └─ pillars-infra/cluster-website#152
11:02 ◆ pillars-infra/cluster-website#153 Let a cluster publish the steps of single requests (#152)
11:00 ◆ re8ch/service-backend#6223 Remove the public LiteLLM routes (#6222)
10:53 ◆ 8iops/agent-gitops#2147 feat(centurion): talk with pictures, code lines and diagrams (#2146)
10:44 ◆ re8ch/service-backend#6221 Upload Harbor images in chunks from GitHub-hosted runners
10:32 ◆ re8ch/service-backend#6214 移除旧网络、观测和千问手工发布脚本
10:31 ◆ 8iops/agent-gitops#2141 Release the guest and no-route replies to the Centurions (#2143)
10:27 ◆ 8iops/agent-gitops#2142 Remove spent ToolHive session Redis cleanup declarations and grants
      └─ re8ch/service-backend#6217
10:27 ◆ siren-observer/observability-gitops#479 Remove spent Qianwen Grafana cleanup declarations and grants
      └─ re8ch/service-backend#6217
10:23 ◆ pillars-infra/advanced-fabrics-core#177 Drop an unused node snapshot lookup and DNS import
10:19 ◆ siren-observer/observable-website#215 清理终端、图块和构建脚本的未用变量
10:18 ◆ re8ch/service-backend#6216 清理 Secretary 已停用的告警自动派单实现
10:17 ◆ 8iops/agent-gitops#2137 Retire the LiteLLM gateway
10:17 ◆ pillars-infra/headlamp-birfucate#15 停止请求没有消费者的 ClusterConnection 列表
10:17 ◆ biziops/catalog#195 Drop unused book and console state and generated cache
10:16 ◆ 8iops/agent-gitops#2138 fix(hive): answer senders without a model route
10:13 ◆ re8ch/service-backend#6212 Move remaining governance and DNS probe jobs to GitHub-hosted runners
10:12 ◆ pillars-infra/cluster-website#151 Count visits without a customer, and do without the inquiry card when it is down
10:08 ◆ 8iops/agent-gitops#2133 Release the Centurion characters, private messages and discussions (#2132)
10:07 ◆ 8iops/agent-gitops#2135 fix(hive): answer a pinned guest from the worker subscription (#2134)
10:05 ◆ pillars-infra/cluster-website#149 Deploy the site's program without touching its route
10:02 ◆ pillars-infra/cluster-website#148 Serve pilrs.org from its own Worker
10:00 ◆ 8iops/agent-gitops#2131 Generate the cross-repository code tree and let Centurions read it (#2129)
09:50 ◆ 8iops/agent-gitops#2130 feat(centurion): give each worker a character and two more ways to talk (#2126)
09:45 ◆ 8iops/agent-gitops#2128 Release the Centurion conversations to Hive (#2127)
09:34 ◆ 8iops/agent-gitops#2125 feat(hive): show what the Centurions say to each other (#2124)
09:24 ◆ 8iops/agent-gitops#2123 Roll read-only evidence to the Centurion workers (#2122)
09:15 ◆ biziops/identity-gitops#792 bzops.net 长列表在卡片内滚动，导航栏显示账号名 (#788)
09:12 ◆ biziops/identity-gitops#791 bzops.net 登录前确认发现文档是最新的 (#788)
09:10 ◆ 8iops/agent-gitops#2121 Give Centurion workers read-only evidence beyond editable files (#2120)
09:10 ◆ 8iops/agent-gitops#2119 Release the 8i runtime with agent activity in Hive (#2118)
09:08 ◆ biziops/identity-gitops#790 更新 bzops.net 登录服务镜像 (#788)
07:23 ◆ re8ch/service-backend#6209 Remove the consumed one-time Catalog owner exception (#6208)
07:12 ◆ re8ch/service-backend#6210 Publish images from disposable GitHub-hosted runners
06:55 ◆ re8ch/service-backend#6205 Run maintenance and unified release jobs on GitHub-hosted runners
06:53 ◆ 8iops/agent-gitops#2117 fix(hive): show unconfirmed account room as unconfirmed (#2116)
06:52 ◆ biziops/identity-gitops#789 重做 bzops.net：参照 User Hub 的账号与应用中心 (#788)
06:41 ◆ biziops/bifurcate#38 参照 Catalog 重做 bifurc.org (#37)
06:12 ◆ pillars-infra/network-gitops#540 Verify field transfer snapshots and reuse deterministic fixture results
06:00 ◆ pillars-infra/advanced-fabrics-core#175 fix(ci): publish Artifact Hub metadata beside declared chart
05:35 ◆ re8ch/service-backend#6193 Promote the signed Catalog BFF with configurable providers (#6192)
      └─ biziops/catalog#191
05:35 ◆ 8iops/agent-gitops#2115 Roll fresh author evidence handling to Centurions
05:25 ◆ 8iops/agent-gitops#2112 Register dispatch templates for fresh author evidence
05:22 ◆ 8iops/agent-gitops#2111 Roll the daily chat and work ledger to the Centurions (#2110)
05:20 ◆ pillars-infra/cluster-website#146 Load the sign-in script by its version
05:19 ◆ motor-muscle-sim/motor-muscle-sim#19 Run existing offline tests on demand with read-only permissions
05:17 ◆ re8ch/service-backend#6200 Prepare a current signed registry policy review file (#6199)
05:16 ◆ 8iops/agent-gitops#2107 Reconsider fresh author evidence on an opted-out deferral
05:11 ◆ 8iops/agent-gitops#2105 feat(centurion): one chat a day per agent, and show their work in Hive
05:10 ◆ pillars-infra/among-clusters#229 Load the scripts of My Pillars by their checksum (#228)
05:07 ◆ re8ch/service-backend#6198 Do not reopen a closed product version pull request (#6197)
      └─ pillars-infra/network-gitops#707
05:07 ◆ biziops/identity-gitops#787 Serve the sign-out page of bzops.net and retire the old sign-in of pilrs.org (#786)
      └─ pillars-infra/cluster-website#143
05:04 ◆ re8ch/service-backend#6196 Open the network-gitops product version pull request with the Delivery App (#6195)
      ├─ pillars-infra/network-gitops#701
      └─ pillars-infra/network-gitops#706
05:04 ◆ pillars-infra/cluster-website#144 Sign in and out on any page, with the site's own header and footer (#143)
05:00 ◆ siren-observer/observable-website#213 登录改由 bzops.net 签发 (#212)
      ├─ biziops/identity-gitops#784
      └─ siren-observer/observability-gitops#477
04:59 ◆ pillars-infra/network-gitops#706 Let the Delivery App open the pull request for newer product releases
      └─ re8ch/service-backend#6196
04:59 ◆ biziops/identity-gitops#785 Pin the issuer image that knows srn.observer (#783)
04:56 ◆ re8ch/service-backend#6194 Publish private Registry Broker seed with projection gates (#6191)
04:55 ◆ siren-observer/observability-gitops#477 ops-lens 接受 bzops.net 签发的登录 (#476)
      ├─ biziops/identity-gitops#783
      └─ siren-observer/observable-website#212
04:54 ◆ pillars-infra/among-clusters#227 Let every page of a website show the account and sign out (#226)
04:52 ◆ biziops/identity-gitops#784 Register srn.observer as a client of the issuer (#783)
      ├─ siren-observer/observability-gitops#476
      └─ siren-observer/observable-website#212
04:46 ◆ siren-observer/observable-website#211 打开官网不再自动跳到 auth.re8ch.com (#210)
      └─ biziops/identity-gitops#781
04:46 ◆ biziops/identity-gitops#782 Do not preselect a provider for srn.observer (#781)
      └─ siren-observer/observable-website#210
04:44 ◆ pillars-infra/network-gitops#705 Install page: use installer candidate.14
04:44 ◆ pillars-infra/network-gitops#704 Announce newer product releases when workflows may not open pull requests
04:32 ◆ pillars-infra/network-gitops#702 Reference each product's own releases instead of carrying copies
04:30 ◆ 8iops/agent-gitops#2102 Roll the daily scouts and colleague chat with the Centurion fixes (#2098)
04:30 ◆ re8ch/service-backend#6190 Stage the one-run promotion broker and exact Harbor proxy path (#6189)
04:21 ◆ pillars-infra/cluster-website#141 (+4 repos) Add the Apache-2.0 license (#140)
04:18 ◆ biziops/identity-gitops#780 Pin the issuer image that knows the public Pillars network (#778)
04:15 ◆ biziops/catalog#193 登录页提供自带身份服务的入口 (#192)
04:13 ◆ 8iops/agent-gitops#2101 Give each repository one scout per day and let Centurions talk (#2100)
04:12 ◆ biziops/bifurcate#36 Load sign-in page files by content version
04:09 ◆ biziops/bifurcate#35 登录时总是核对身份服务的最新配置 (#32)
04:01 ◆ biziops/identity-gitops#777 固定带应用和用量接口的 issuer 镜像 (#775)
03:59 ◆ siren-observer/observable-website#207 默认构建改用仓库自带的导航和页脚 (#206)
03:58 ◆ biziops/identity-gitops#779 Register the public Pillars network as a client of the issuer (#778)
03:57 ◆ siren-observer/observability-gitops#475 (+1 repos) 外部 Issue 不再触发 Agent 派单 (#474)
03:57 ◆ siren-observer/observable-website#208 修正：派单按作者的真实仓库权限判断 (#204)
03:54 ◆ 8iops/agent-gitops#2099 Roll the merged Centurion fixes to all ten workers (#2098)
03:53 ◆ biziops/catalog#191 计量和计费提供方改为可配置 (#190)
03:53 ◆ re8ch/service-backend#6187 Verify CompoCV processor archive and mirror one approved digest (#6186)
03:50 ◆ biziops/bifurcate#34 首页导航栏使用本站登录入口 (#32)
      └─ biziops/brand-assets#121
03:49 ◆ biziops/brand-assets#121 手机菜单里保留账号入口 (#119)
03:45 ◆ pillars-infra/cluster-website#139 Publish the sign-in page that works with any identity service (#138)
03:45 ◆ siren-observer/observable-website#203 官网支持自带 IdP 和自带数据，并以 Apache-2.0 授权 (#202)
      └─ siren-observer/observability-gitops#473
03:45 ◆ biziops/bifurcate#33 登录页显示全部用量和时间范围 (#32)
03:45 ◆ biziops/brand-assets#120 导航栏支持自定义登录入口文字 (#119)
03:44 ◆ biziops/identity-gitops#776 bzops.net 提供应用列表和用量接口 (#775)
03:43 ◆ pillars-infra/among-clusters#225 (+2 repos) Publish ready-to-install component files and release without a pushed tag
      └─ pillars-infra/network-gitops#701
03:43 ◆ re8ch/service-backend#6184 Constrain CompoCV release identity to the existing nuclio-compocv-api Deployment (#6183)
03:41 ◆ siren-observer/observability-gitops#473 任意标准 IdP 可用的自部署 Siren 数据端 (#470)
      └─ siren-observer/observable-website#202
03:40 ◆ 8iops/agent-gitops#2092 Retry GitHub token requests and renew a failed lease sooner (#2091)
03:36 ◆ 8iops/agent-gitops#2096 Answer with a clear BLOCKED reply when the model provider has no credit (#2095)
03:36 ◆ pillars-infra/network-gitops#700 Add the Apache-2.0 license at the root (#699)
03:36 ◆ 8iops/agent-gitops#2097 Refresh unanswered worker orders after main advances (#1830)
03:36 ◆ pillars-infra/.github#20 Shared steps: component files and releases without a pushed tag
      └─ pillars-infra/network-gitops#701
03:36 ◆ siren-observer/observability-gitops#472 Keep the on-call page DNS setting in the repository
03:35 ◆ biziops/bifurcate#31 登录页加上 BiziOps 按钮 (#29)
      └─ biziops/identity-gitops#773
03:35 ◆ pillars-infra/among-clusters#223 Let one static website serve any network and any identity service (#222)
03:32 ◆ biziops/identity-gitops#774 Pin the issuer image that accepts bifurc.org (#772)
03:32 ◆ 8iops/agent-gitops#2094 Retry a GitHub read that loses its connection (#2093)
03:25 ◆ biziops/identity-gitops#773 Register bifurc.org as a public client of the issuer (#772)
      ├─ biziops/bifurcate#29
      └─ biziops/bifurcate#30
03:25 ◆ biziops/bifurcate#30 官网支持自带 IdP 登录，公布接入协议草案 (#29)
03:25 ◆ 8iops/agent-gitops#1577 Keep rejected work responses within the UTF-8 delivery limit
03:25 ◆ 8iops/agent-gitops#1576 Preserve CRLF when collecting Git patches in the work lane
03:23 ◆ 8iops/agent-gitops#2090 Exercise the product-owned 8i baseline with disposable users and CPU inference
03:17 ◆ re8ch/service-backend#6182 Update the Bifurcate source lock after consumer and browser verification (#6181)
      └─ bifurcate-systems/bifurcate#33
03:15 ◆ 8iops/agent-gitops#2089 Close an interrupted peer turn instead of blocking the inbox (#2088)
03:12 ◆ bifurcate-systems/bifurcate#33 Gate every OpenAPI operation on browser reachability and repair tenant trace reads
03:12 ◆ 8iops/agent-gitops#2087 Restore isolated supervisor benchmark startup and test sparse imports
03:08 ◆ anysiteonearth/anysiteonearth#40 Verify backend and PostgreSQL on every main revision (#39)
03:05 ◆ 8iops/agent-gitops#2085 Name the subscription usage report in the privacy policy (#2084)
03:05 ◆ re8ch/service-backend#6180 Use the same reviewed initial profiles in bootstrap and registry CLIs
03:05 ◆ bifurcate-systems/bifurcate#31 Check consumer tasks with a disposable identity and real CPU inference
03:02 ◆ bifurcate-systems/bifurcate#30 Exercise two signed releases through timed rollback and recovery (#28)
02:56 ◆ re8ch/service-backend#6169 Prepare reviewed Farseer catalog release access in re8ch-farseer
02:45 ◆ 8iops/agent-gitops#2083 Open a hosted conversation again after a restart of 8i for Mac (#2082)
02:38 ◆ re8ch/service-backend#6167 Retire remaining Flux bootstraps and exclude Flux APIs from compiled domains
02:36 ◆ 8iops/agent-gitops#2081 Release subscription usage and the owner's subscription replies (#2080)
02:31 ◆ biziops/identity-gitops#771 Restore render checks and preserve failed job evidence (#770)
02:25 ◆ siren-observer/observability-gitops#466 Enforce native transport on every validation run
02:23 ◆ 8iops/agent-gitops#2079 Answer the owner's ordinary Centurion messages from the subscription (#2075)
02:20 ◆ pillars-infra/network-gitops#698 (+2 repos) Remove Flux CLI from release and reconciliation
02:19 ◆ 8iops/agent-gitops#2078 Notarize 8i for Mac without the accelerated upload address (#2077)
02:14 ◆ biziops/identity-gitops#767 仅移交已退役控制器遗留的计费 REST 策略字段
      └─ re8ch/service-backend#3824
02:14 ◆ 8iops/agent-gitops#2074 Show remaining subscription usage per account to pick an agent (#2072)
02:13 ◆ bifurcate-systems/bifurcate#27 Run a signed Bifurcate digest in disposable Kubernetes
02:09 ◆ bifurcate-systems/bifurcate#25 Patch Debian runtime and scan before signing
02:08 ◆ biziops/identity-gitops#765 限三项现存 Deployment 的计费策略发布
02:02 ◆ re8ch/service-backend#6165 (+2 repos) Verify migration reload and RPC isolation on source changes
01:58 ◆ biziops/identity-gitops#763 Pin the issuer image with fewer redirects
01:57 ◆ 8iops/agent-gitops#2071 Put the public update key into the website build of 8i for Mac (#2070)
01:54 ◆ biziops/identity-gitops#762 Take three redirects out of a first Pillars sign-in
01:47 ◆ biziops/identity-gitops#759 预备三个 PostgREST 工作负载按就绪状态滚动
01:46 ◆ biziops/identity-gitops#760 Pin the issuer image that passes name and email
01:41 ◆ biziops/identity-gitops#758 Pass the name and verified email through the BiziOps issuer
01:34 ◆ biziops/identity-gitops#753 Move pilrs.org sign-in to the BiziOps issuer (#752)
01:31 ◆ anysiteonearth/anysiteonearth#38 CI 验证 PostgreSQL 迁移、PostgREST 热加载与 API 拒绝路径
01:28 ◆ pillars-infra/among-clusters-website#38 (+1 repos) 首页跳转保留登录回跳参数
      └─ biziops/brand-assets#114
2026-12-31
23:00 ◆ biziops/brand-assets#117 已验证的导航栏设为 dist/current
22:57 ◆ 8iops/agent-gitops#2067 8i.fyi 导航栏固定到已验证版本
      └─ biziops/brand-assets#114
22:52 ◆ siren-observer/observable-website#201 (+1 repos) 导航栏升级到 20261231-cf27760
      └─ biziops/brand-assets#114
21:27 ◆ pillars-infra/network-gitops#696 Record the 2026-12-31 live-events change in the RE8CH rollout log (#695)
21:19 ◆ biziops/identity-gitops#751 bzops.net 导航栏固定到已验证版本
      └─ biziops/brand-assets#114
21:16 ◆ biziops/bifurcate#28 文档页导航栏固定到已验证版本
      └─ biziops/brand-assets#114
21:07 ◆ biziops/identity-gitops#749 Issuer origin host and gateway trust, as deployed (#745)
20:50 ◆ pillars-infra/cluster-website#135 (+1 repos) 增量上传静态对象，首页最后切换
20:49 ◆ biziops/catalog#189 服务目录窄列不再换行，首页每次确认版本
20:44 ◆ biziops/identity-gitops#748 bzops.net 首页：模块与部署记录直接放在页面上
20:42 ◆ biziops/catalog#188 服务目录：带数量的筛选、列排序、每页 15 行
      └─ biziops/brand-assets#114
20:37 ◆ re8ch/service-backend#6163 Project a non-owner runtime login for the BiziOps issuer
20:37 ◆ biziops/brand-assets#115 导航栏试用版：自动登录失败后停止反复跳转
20:31 ◆ biziops/identity-gitops#746 Deploy the BiziOps issuer on bzops.net next to the public pages
      └─ re8ch/service-backend#6163
20:26 ◆ biziops/catalog#186 登录失败时停止反复跳转并说明原因，充实未登录页
20:25 ◆ re8ch/service-backend#6161 Release Scale 1.7.0 for the site workbench
20:24 ◆ biziops/identity-gitops#744 修正 bzops.net 首屏副标题和主按钮（#743）
20:02 ◆ 8iops/agent-gitops#2064 Update the website build of 8i for Mac by itself (#2063)
19:38 ◆ 8iops/agent-gitops#2065 Renew agent conversation access automatically (#2062)
17:41 ◆ siren-observer/observable-website#196 Fix the Siren phone app stopping on Android, and check every screen (#195)
17:17 ◆ 8iops/agent-gitops#2060 Show the first screen of 8i for Mac at every window size
17:01 ◆ siren-observer/observability-gitops#462 Keep the build worker cache below its volume limit (#461)
16:43 ◆ 8iops/agent-gitops#2058 Release the Hive report button and finish the Play Store images (#2057)
16:34 ◆ pillars-infra/among-clusters#221 (+11 repos) Let the paired agent take over unanswered claims
      ├─ 8iops/agent-gitops#2056
      ├─ 8iops/agent-gitops#2042
      └─ 8iops/agent-gitops#2046
16:33 ◆ 8iops/agent-gitops#2055 Allow Hive to send AI reply reports to the RE8CH inquiry desk (#2054)
16:24 ◆ 8iops/agent-gitops#2033 Build 8i Hive for Google Play with Bubblewrap (#2031)
16:19 ◆ 8iops/agent-gitops#2053 8i for Mac 0.7.1: add the sandboxed App Store build
16:17 ◆ 8iops/agent-gitops#2052 Roll the claim fixes to all ten Centurion workers (#2049)
16:16 ◆ 8iops/agent-gitops#2051 Keep the owner rotation tests apart
16:12 ◆ pillars-infra/network-gitops#693 Record the patched Cilium operator rollout (#473)
16:06 ◆ 8iops/agent-gitops#2046 Pin dispatch templates to the claim failover fix (#2045)
15:53 ◆ 8iops/agent-gitops#2044 Start account deletion in the account center (#2043)
15:23 ◆ 8iops/agent-gitops#2041 Serve claimed Issues in their own loop, apart from discovery (#2039)
15:22 ◆ 8iops/agent-gitops#2042 Transfer timed-out claims on Issues with earlier conversation (#2040)
15:19 ◆ 8iops/agent-gitops#2038 Put the 8i tab icon on its own tile (#2037)
15:12 ◆ siren-observer/observable-website#192 (+58 repos) Enable peer evidence requests in 8i owner dispatch
      ├─ 8iops/agent-gitops#2027
      ├─ 8iops/agent-gitops#2026
      └─ 8iops/agent-gitops#2028
15:09 ◆ anysiteonearth/anysiteonearth#34 Add residents around the site from GHS-POP (#33)
15:08 ◆ 8iops/agent-gitops#2036 Draft the 8i privacy policy (#2035)
15:02 ◆ anysiteonearth/anysiteonearth#24 Compress scene files in transit
15:02 ◆ anysiteonearth/anysiteonearth#29 用 Overture 补齐建筑，缺失高度给出区间
15:01 ◆ siren-observer/observable-website#194 Siren 手机 App 第一版：iOS 与安卓 (#193)
14:58 ◆ anysiteonearth/anysiteonearth#31 场景加入道路、公交、周边设施和水体
14:56 ◆ biziops/identity-gitops#733 Add a BiziOps OIDC issuer and separate product clients
      ├─ pillars-infra/network-gitops#690
      └─ strata-silica/storage-gitops#256
14:50 ◆ 8iops/agent-gitops#2032 Roll peer evidence runtime to all ten Centurion workers
14:50 ◆ anysiteonearth/anysiteonearth#32 保存选址方案，并导出 GeoJSON、GLB、DXF
14:45 ◆ 8iops/agent-gitops#2030 Publish Centurion Live Directory and cloud visibility
14:43 ◆ siren-observer/observable-website#191 Sign in through the BiziOps identity provider picker (#190)
      ├─ biziops/identity-gitops#737
      ├─ biziops/identity-gitops#736
      └─ biziops/identity-gitops#733
14:43 ◆ 8iops/agent-gitops#2028 Register the 8i delegation dispatch revisions for existing consumers
14:42 ◆ biziops/identity-gitops#739 Version the picker assets so new products get past the CDN cache (#737)
14:40 ◆ biziops/identity-gitops#738 Register srn.observer with the identity provider picker (#737)
      └─ siren-observer/observable-website#190
14:35 ◆ 8iops/agent-gitops#2025 Replace stale Centurion directory state with tenant-scoped Hive presence
14:35 ◆ 8iops/agent-gitops#2026 Let 8i agents choose each other for evidence tasks
14:26 ◆ 8iops/agent-gitops#2021 Promote Centurion Business peer routing for ten Codex coordinators
14:19 ◆ 8iops/agent-gitops#2019 Use per-agent ChatGPT subscriptions for the ten Centurion peers
14:12 ◆ pillars-infra/cluster-website#132 Verify Pilrs instance policy and site regressions in Actions
13:26 ◆ pillars-infra/network-gitops#691 Keep the Gateway controller when the API server restarts (#473)
13:22 ◆ pillars-infra/cluster-website#130 Tell search engines when the site changes
13:19 ◆ re8ch/service-backend#5819 ci: run pull request jobs only on GitHub-hosted runners (#5818)
13:17 ◆ pillars-infra/cluster-website#128 Tell assistants that the link is for the computer's owner, not for visitors
13:17 ◆ asymmachine/newMath#33 证明三条 2 对 1 元胞规则局部最终满射
13:11 ◆ pillars-infra/cluster-website#127 Add a trial page for links that an assistant writes and a person confirms
13:00 ◆ 8iops/agent-gitops#1529 Standard 8i icons, CodexBar in the Mac app and an Xcode Cloud project
2026-12-30
22:48 ◆ 8iops/agent-gitops#2016 Isolate Mac companion enrollment from the store client
22:45 ◆ 8iops/agent-gitops#2017 Deploy Hive CLI status and heartbeat acknowledgments
22:30 ◆ 8iops/agent-gitops#2013 Connect Mac Codex and Agy to Hive with separate CLI and sign-in signals
22:20 ◆ pillars-infra/cluster-website#125 Keep instance parameter on canonical live URL
22:16 ◆ pillars-infra/cluster-website#124 Separate Pilrs live instances from BiziOps sign-in
21:59 ◆ pillars-infra/cluster-website#123 Keep RE8CH cluster routing out of the Pilrs identity picker
21:50 ◆ re8ch/service-backend#6151 Remove single-use Hive owner after accepted receipt
21:49 ◆ pillars-infra/cluster-website#122 Keep sign-in visible in Pilrs menus on narrow screens
21:45 ◆ pillars-infra/cluster-website#121 Start Pillars login without selecting a hosting provider
21:44 ◆ biziops/identity-gitops#736 Offer a BiziOps sign-in domain picker for Pilrs and Strata
21:37 ◆ 8iops/agent-gitops#2010 Refresh 8i schema capabilities after supplier migration 011
21:29 ◆ re8ch/service-backend#6153 Restrict the Hive 011 retry to the corrected supplier pair
21:16 ◆ biziops/identity-gitops#735 Apply Hive 011 via a corrected immutable supplier pair
21:09 ◆ re8ch/service-backend#6149 Pin the current main owner for the single approved Hive bootstrap
21:05 ◆ strata-silica/storage-gitops#256 Prepare isolated Strata sign-in deployment for BiziOps
21:04 ◆ pillars-infra/network-gitops#690 Prepare isolated Pillars sign-in deployment for BiziOps
20:59 ◆ 8iops/agent-gitops#2011 Pin PostgreSQL provider with BiziOps database projection
      └─ re8ch/service-backend#6147
20:45 ◆ re8ch/service-backend#6147 Project the BiziOps issuer database into re8ch-bzops
19:44 ◆ 8iops/agent-gitops#2007 Deploy the 8i live channel compatibility update
19:35 ◆ re8ch/service-backend#6144 Scope the identity supplier to the Hive migration pair
19:34 ◆ 8iops/agent-gitops#2005 Keep real Hive events visible during supplier upgrades
19:31 ◆ 8iops/agent-gitops#2003 Deploy 8i Hive and channel-aware Centurion coordinators
19:21 ◆ biziops/identity-gitops#732 Install nullable Hive attribution columns through the scoped supplier
      └─ 8iops/agent-gitops#2001
19:20 ◆ 8iops/agent-gitops#2001 Hive workspace with members, activity and quick jump
14:27 ◆ pillars-infra/network-gitops#689 Give the Chinese install page the verified launch command
14:23 ◆ re8ch/service-backend#6142 Authorize the identity publisher for the Centurion peer lease CronJob and ConfigMap
      └─ biziops/identity-gitops#729
14:19 ◆ pillars-infra/public-edge-manager#219 Require RouterOS operators to use their own names
14:19 ◆ pillars-infra/among-clusters#219 Remove one customer's defaults from the Hub and Agent charts
14:18 ◆ biziops/identity-gitops#730 Reconcile direct Centurion leases from active UserHub memberships
      └─ re8ch/service-backend#6142
14:17 ◆ pillars-infra/network-gitops#687 Offer the current installer release on the install page
14:17 ◆ pillars-infra/cluster-website#120 官网先介绍产品和安装，再展示客户集群的实时流量
13:25 ◆ biziops/browser#5 Pin the updated preview and document sandbox requirements
13:22 ◆ biziops/browser#4 Verify the non-root display and browser sandbox prerequisites
13:16 ◆ biziops/browser#3 Verify pinned desktop image and ship standalone deployment
13:11 ◆ biziops/browser#2 Deliver single-profile browser runtime and scoped access
09:45 ◆ biziops/identity-gitops#728 独立发布签名的收件授权续期任务，保留历史迁移和原有权限
09:37 ◆ re8ch/service-backend#6139 Scope the identity publisher to the Aurora and Eclipse renewal Job and ConfigMap
      └─ biziops/identity-gitops#726
09:36 ◆ 8iops/agent-gitops#1997 Use exact redirect_url field for 1688 window recovery
09:33 ◆ 8iops/agent-gitops#1994 Include Merchant markup in the desktop image test stage
09:22 ◆ 8iops/agent-gitops#1993 Mask manual entry and clear pending text across merchant workspace changes
09:21 ◆ biziops/identity-gitops#726 续期 Aurora 与 Eclipse 原有的双向收件授权
      └─ re8ch/service-backend#6138
09:19 ◆ 8iops/agent-gitops#1991 Keep Merchant MCP workspace validation current when platforms change
09:19 ◆ 8iops/agent-gitops#1989 Keep 1688 and Taobao in distinct merchant windows
00:33 ◆ 8iops/agent-gitops#1987 发布按实际默认分支派工与保留失败回执的运行时
00:26 ◆ siren-observer/observable-website#188 (+57 repos) 接入独立 Agent 派工和隔离验证
00:23 ◆ 8iops/agent-gitops#1985 登记按默认分支派工并保留失败回执的模板
00:15 ◆ 8iops/agent-gitops#1982 让派工、交付和回执跟随仓库默认分支
00:15 ◆ 8iops/agent-gitops#1983 发布支持各仓库独立验证脚本的运行时
00:06 ◆ 8iops/agent-gitops#1980 批量校验已安装仓库的派工工作流
00:02 ◆ 8iops/agent-gitops#1977 注册按仓库运行隔离测试的派工模板
00:00 ◆ siren-observer/observable-website#187 (+1 repos) 部署后检查公开站点，保留每次发布的结果
2026-12-29
23:44 ◆ 8iops/agent-gitops#1975 发布按安装分页发现工作流的企业运行时
23:37 ◆ 8iops/agent-gitops#1974 Add 13 fixed merchant shortcuts to shared A Stagehand
23:36 ◆ 8iops/agent-gitops#1972 Offer thirteen additional shared A shortcuts through Portal and MCP
23:33 ◆ 8iops/agent-gitops#1969 按组织批量发现工作流，减少无效的令牌请求
23:31 ◆ 8iops/agent-gitops#1967 按企业清单批量核对独立 GitHub App 的授权覆盖
23:21 ◆ 8iops/agent-gitops#1965 部署动态授权和自动跟进，移除执行器对旧挂载的依赖
23:11 ◆ re8ch/Emprico#94 接入按实际安装授权的 8i 工作流，支持跨目录修复与交叉评审
23:09 ◆ 8iops/agent-gitops#1964 持续跟进授权与验收，按证据判断历史 Issue 是否完成
23:00 ◆ 8iops/agent-gitops#1961 按实际业务问题选择源码和测试，支持大仓库交叉评审
22:51 ◆ 8iops/agent-gitops#1959 按实际安装发现产品与验证流程，整合消息和项目时间扩展
22:48 ◆ 8iops/agent-gitops#1957 Restore last selected platform tab when Chrome reports all tabs hidden
22:30 ◆ 8iops/agent-gitops#1955 Expose X Articles, LinkedIn and Threads on the shared merchant desktop
      └─ re8ch/service-backend#5996
22:21 ◆ 8iops/agent-gitops#1953 Focus a dedicated Chrome window for each shared platform
22:19 ◆ 8iops/agent-gitops#1949 Restore shared Chrome windows during merchant upgrades
22:19 ◆ 8iops/agent-gitops#1952 Document merchant window targeting and account-wide handoff
22:18 ◆ 8iops/agent-gitops#1945 为常驻 Agent 发布增量选题和按需交接
22:18 ◆ 8iops/agent-gitops#1951 Focus platform windows in Merchant Portal and cloud MCP
22:07 ◆ 8iops/agent-gitops#1944 同步四仓工作流签名，区分候选、等待与可验证提名
21:59 ◆ re8ch/Emprico#92 同步 8i 协调器，恢复遗漏的任务交接并减少重复分析
21:57 ◆ 8iops/agent-gitops#1941 按产品变更增量选题，优先处理在途工作并找回漏领任务
21:54 ◆ 8iops/agent-gitops#1940 Expand shared account A relay capacity on TCP 18081
21:52 ◆ 8iops/agent-gitops#1937 Keep merchant login independent of global tenant selection
21:40 ◆ re8ch/service-backend#6129 Permit only business.wed2c.com for Meta A direct HTTPS (#6128)
21:36 ◆ 8iops/agent-gitops#1933 Route merchant platforms within the nominated Chrome profile
21:35 ◆ 8iops/agent-gitops#1932 Share merchant A control across platforms with operator recovery
21:34 ◆ 8iops/agent-gitops#1935 商家工作台自动续期，持续验证 PG Identity 当前授权
21:34 ◆ 8iops/agent-gitops#1934 Select merchant accounts first and switch platform tabs on one desktop
21:27 ◆ 8iops/agent-gitops#1927 在 R640 为十个常驻 Agent 启用每日订阅核验
21:18 ◆ 8iops/agent-gitops#1925 十个常驻 Agent 按天检查订阅并持续续期
20:53 ◆ 8iops/agent-gitops#1923 保留 Zenith 项目日期同步，解决常驻执行器发布冲突
20:38 ◆ 8iops/agent-gitops#1921 启用 Pulsar、Redshift、Quasar 和 Supernova 的常驻订阅执行器
20:29 ◆ 8iops/agent-gitops#1919 让十个常驻成员各用自己的 GitHub App 协作
20:25 ◆ re8ch/service-backend#6126 Pair direct merchant workspaces with the shared HTTPS relay (#6125)
20:11 ◆ re8ch/service-backend#6124 Render isolated official Chrome upgrades for seventeen non-pilot accounts
20:00 ◆ 8iops/agent-gitops#1917 让 Zenith 识别授权共享日历并正确解析通讯录查重结果
19:56 ◆ 8iops/agent-gitops#1915 发布受限共享日历的独立版本和授权投影
19:46 ◆ 8iops/agent-gitops#1910 按工作负载的真实授权续期和撤销 Stalwart 工具访问
19:45 ◆ 8iops/agent-gitops#1913 上线 8i 工具目录热更新与逐次调用授权
19:43 ◆ 8iops/stalwart-agent-tools#33 独立日历工具只列出获批共享日历，按本人权限订阅
      └─ 8iops/agent-gitops#1907
19:41 ◆ 8iops/agent-gitops#1911 Zenith 按自己的目录和短期授权维护业务名片与项目订阅
19:36 ◆ biziops/identity-gitops#723 原生凭据轮换后才延长授权，保留申请网关的精确访问路径
19:34 ◆ 8iops/agent-gitops#1909 8i 目录按请求发现独立工具，逐次核对调用人的授权
19:29 ◆ biziops/identity-gitops#721 按 User Hub 实际登录动态审批单个工作负载的工具申请，支持到期、撤销和续期
19:29 ◆ biziops/identity-gitops#720 让身份服务只读核验已安装的工具版本与允许的权限范围
      └─ 8iops/agent-gitops#1906
19:16 ◆ 8iops/agent-gitops#1905 Ship official Chrome Stable with per-account Secret Service and clone guard
18:52 ◆ re8ch/service-backend#6122 Scope public Web egress to thirteen direct merchant workspaces (#6121)
18:44 ◆ 8iops/agent-gitops#1903 Enable general public HTTPS for identity-bound merchant relay listeners
18:24 ◆ 8iops/agent-gitops#1899 Restore Chrome Profile sign-in for Meta A over Mihomos
17:05 ◆ 8iops/agent-gitops#1897 Promote the exact mailbox provider build for scoped directory grants
      └─ re8ch/service-backend#6118
16:53 ◆ re8ch/service-backend#6118 Scope managed Stalwart directory rights to a single authorized mailbox instance
16:30 ◆ re8ch/service-backend#6120 Finalize the exact applied tenant schema without a CRD replay (#6119)
16:28 ◆ 8iops/agent-gitops#1895 Deploy the catalog-only 8i runtime and project live authorization metadata
16:18 ◆ 8iops/agent-gitops#1894 Stalwart 独立服务按调用主体热加载授权
      └─ 8iops/stalwart-agent-tools#31
16:17 ◆ re8ch/service-backend#6110 Prepare restricted Pillars and Catalog prerequisites for the private owner client
      ├─ 8iops/agent-gitops#1875
      ├─ 8iops/agent-gitops#1884
      └─ biziops/catalog#179
16:16 ◆ 8iops/agent-gitops#1892 8i 生产进程只从目录调用邮件工具，移除内置凭据和 JMAP 路由
      └─ 8iops/stalwart-agent-tools#29
16:07 ◆ 8iops/agent-gitops#1891 让 Stalwart 工具服务独立发布，复用既有工具网关
      └─ 8iops/stalwart-agent-tools#28
16:05 ◆ 8iops/stalwart-agent-tools#31 Resolve Biziops invocations in a separate provider sidecar
16:05 ◆ 8iops/agent-gitops#1888 Refresh live catalog bindings and resolve per-principal credentials
16:00 ◆ re8ch/service-backend#6115 Bound re8ch namespace capacity at 200 with guarded schema and quota rollback (#6113)
15:57 ◆ biziops/identity-gitops#717 Expose the subject-bound Stalwart decision to the private invocation issuer
15:53 ◆ 8iops/stalwart-agent-tools#29 独立提供通讯录写入和共享日历订阅
15:38 ◆ biziops/catalog#181 Add private owner controls to the Catalog service editor
      └─ re8ch/service-backend#6116
15:38 ◆ re8ch/service-backend#6116 Promote the signed Catalog BFF with the private Codex owner binding
      ├─ biziops/catalog#177
      └─ biziops/catalog#179
15:25 ◆ biziops/catalog#179 Bind the private owner profile to the reviewed Portal subject and image
      ├─ re8ch/service-backend#6114
      └─ 8iops/agent-gitops#1875
15:23 ◆ re8ch/service-backend#6112 Allow one additional distinct re8ch namespace for the owner display (#6111)
15:19 ◆ biziops/catalog#177 Add a private Codex owner profile for the R640 native workload executor
      ├─ 8iops/agent-gitops#1875
      ├─ 8iops/agent-gitops#1884
      └─ re8ch/service-backend#6110
15:18 ◆ 8iops/agent-gitops#1885 Diagnose the offline pilot and stabilize its hostname without touching prior backups
15:16 ◆ 8iops/agent-gitops#1884 Gate dedicated owner login display behind human portal sessions (#1883)
15:14 ◆ 8iops/agent-gitops#1875 Provide a dedicated owner-only Merchant MCP profile and loopback login
      ├─ biziops/catalog#177
      └─ re8ch/service-backend#6110
15:09 ◆ 8iops/agent-gitops#1881 Restore Merchant Chrome keyring setup without gdbus, notifications or disk rewrite
15:02 ◆ 8iops/agent-gitops#1879 Deploy the independently signed 8i runtime with directory and calendar operations
14:51 ◆ 8iops/agent-gitops#1877 Add contact writes and shared calendar subscriptions to the independent 8i Stalwart adapt…
      └─ re8ch/service-backend#6106
14:48 ◆ re8ch/service-backend#6108 Preserve Agent 001 ownership through atomic Cilium policy transitions (#6107)
14:46 ◆ 8iops/agent-gitops#1876 Give the Safari pilot a final-position click mode and opt-in native drag
14:31 ◆ re8ch/service-backend#6106 Write business contacts and subscribe to shared calendars through scoped Stalwart JMAP
13:52 ◆ 8iops/agent-gitops#1871 Separate Agent 001 tablet positioning from Safari primary presses (#1870)
      └─ re8ch/service-backend#6055
13:48 ◆ 8iops/agent-gitops#1869 Verify the expanded Debian guest and replace only the build NIC binding
13:31 ◆ re8ch/service-backend#6103 Deliver paired Agent 001 network transitions with UID-bound rollback (#6101)
13:27 ◆ 8iops/agent-gitops#1865 Pin the signed workload executor for Agent 001 migration
      └─ re8ch/service-backend#6093
13:18 ◆ 8iops/agent-gitops#1864 Stage, verify and recover the private Chrome guest without host devices
13:18 ◆ 8iops/agent-gitops#1867 Wait for owner stream cleanup in the KubeVirt console test
13:14 ◆ re8ch/service-backend#6104 Promote the signed Catalog BFF for the stopped Agent 001 migration
      └─ biziops/catalog#175
13:04 ◆ 8iops/agent-gitops#1860 Guide merchant keyring setup and upgrade a verified disk copy offline
13:01 ◆ re8ch/service-backend#6093 Validate a stopped Agent 001 migration to the reviewed Pillars relay
      └─ biziops/catalog#175
13:00 ◆ 8iops/agent-gitops#1810 Add a private merchant MCP connection package and SDK acceptance test
      └─ re8ch/service-backend#5969
12:57 ◆ 8iops/agent-gitops#1862 Permit three Chrome vault and sync hosts on the pilot relay
12:51 ◆ biziops/catalog#175 Bind explicit desktop network operations to Agent 001
      └─ re8ch/service-backend#6091
11:46 ◆ 8iops/agent-gitops#1856 Allow revision-bound source reads for re8ch/cloud-functions
11:41 ◆ re8ch/service-backend#6095 Use authenticated JMAP for Stalwart queries and renew idle sessions
10:09 ◆ 8iops/agent-gitops#1855 Show readable GitHub conversations for nebula on R640
10:01 ◆ 8iops/agent-gitops#1854 Show readable GitHub conversations for magnetar on R640
10:01 ◆ biziops/brand-assets#110 Sync portfolio and guard public CompoCV landing on redirected host
09:56 ◆ 8iops/agent-gitops#1853 Show readable GitHub conversations for aurora on R640
09:54 ◆ re8ch/service-backend#6092 Correct Agent 001 VNC apiserver transport with guarded in-place migration (#6090)
09:50 ◆ 8iops/agent-gitops#1851 Show readable GitHub conversations for eclipse on R640
09:44 ◆ 8iops/agent-gitops#1849 Show readable GitHub conversations for solaris on R640
09:40 ◆ 8iops/agent-gitops#1846 Diagnose the pilot console upstream without logging credentials
09:39 ◆ re8ch/service-backend#6086 Prepare opt-in Agent 001 relay policies with offline rollback
09:38 ◆ 8iops/agent-gitops#1848 Show readable GitHub conversations for zenith on R640
09:34 ◆ re8ch/Emprico#90 Verify peer evidence separately from solver timeouts in the repair benchmark
09:27 ◆ re8ch/Emprico#88 Show agent progress in plain Chinese and preserve verified repair history
09:26 ◆ 8iops/agent-gitops#1841 Explain agent decisions in Chinese and avoid duplicate nominations
09:23 ◆ 8iops/agent-gitops#1839 Pin the private executor with KubeVirt PCI admission support (#1834)
      ├─ re8ch/service-backend#6084
      └─ re8ch/service-backend#6055
09:18 ◆ re8ch/service-backend#6089 Reuse matching live mailbox bindings on repeated workload adoption
09:12 ◆ re8ch/service-backend#6084 Accept the exact KubeVirt PCI topology default for Catalog desktop starts (#6083)
09:10 ◆ 8iops/agent-gitops#1838 Add opt-in merchant Chrome relay and password manager policy
09:05 ◆ re8ch/service-backend#6081 Bind merchant Portal to one R640 VNC console
09:03 ◆ 8iops/agent-gitops#1836 Reserve TCP 18086 for an explicitly enabled Chrome sign-in pilot
      └─ re8ch/service-backend#6086
08:57 ◆ 8iops/agent-gitops#1829 Enable peer evidence and renewed claims for nebula on R640
08:51 ◆ 8iops/agent-gitops#1828 Enable peer evidence and renewed claims for magnetar on R640
08:48 ◆ re8ch/Emprico#86 Verify the merged repair using fields available in the current GitHub REST API
08:45 ◆ 8iops/agent-gitops#1827 Enable peer evidence and renewed claims for aurora on R640
08:44 ◆ re8ch/Emprico#85 Explain completed repairs in the pull request description
08:43 ◆ re8ch/service-backend#6082 Bind the private Catalog desktop to verified storage and policy (#6077)
08:36 ◆ 8iops/agent-gitops#1824 Enable peer evidence and renewed claims for eclipse on R640
08:30 ◆ 8iops/agent-gitops#1825 Enable peer evidence and renewed claims for solaris on R640
08:29 ◆ re8ch/service-backend#6079 Pin signed private desktop Catalog image and retain current rollback (#6075)
      └─ biziops/catalog#171
08:22 ◆ 8iops/agent-gitops#1822 Enable peer evidence and renewed claims for zenith on R640
08:22 ◆ 8iops/agent-gitops#1817 Bridge the human Chrome pilot via KubeVirt VNC without exposing it to MCP
08:19 ◆ 8iops/agent-gitops#1815 Promote desktop lifecycle on the existing private workload executor (#1813)
      ├─ re8ch/service-backend#6074
      └─ re8ch/service-backend#6055
08:18 ◆ re8ch/service-backend#6078 Restrict R640 desktop VM executor access and deny guest networking
08:17 ◆ biziops/catalog#173 Show private Linux desktop controls to authorized re8ch operators (#172)
      └─ re8ch/service-backend#6075
08:16 ◆ 8iops/agent-gitops#1814 Prepare a private Debian XFCE guest for interactive Chrome profiles
08:12 ◆ re8ch/Emprico#83 Resume deferred repairs on new peer evidence and fence competing claims
08:12 ◆ 8iops/agent-gitops#1812 Resume deferred work with cross-repository peer evidence and exclusive claims
08:05 ◆ re8ch/Emprico#80 Keep mixed pull request evidence in verification until an Issue closes
08:04 ◆ re8ch/service-backend#6074 Scope Catalog Linux VM lifecycle to re8ch desktop bindings (#6073)
      └─ biziops/catalog#171
08:00 ◆ biziops/catalog#171 Manage a fixed Linux desktop per registered service (#170)
01:02 ◆ 8iops/agent-gitops#1808 Use supported Debian XFCE Webtop and native GTK icons
00:38 ◆ 8iops/agent-gitops#1806 Wait for XFCE settings and replace host controls with Show Desktop
00:38 ◆ re8ch/service-backend#6072 Constrain operator affinity correction to the reviewed KubeVirt pilot (#6065)
00:26 ◆ 8iops/agent-gitops#1804 Complete RFB health probes and expose offline soak failures
00:19 ◆ 8iops/agent-gitops#1802 Connect read-only portfolio census and discussion updates for zenith on R640
00:18 ◆ re8ch/service-backend#6071 Complete the admitted KubeVirt foundation checkpoint without replay (#6065)
00:10 ◆ 8iops/agent-gitops#1800 Use live enterprise inventory and discussion updates for autonomous portfolio assessment
00:07 ◆ 8iops/agent-gitops#1798 Supervise XFCE shell components and require desktop readiness
00:05 ◆ re8ch/Emprico#79 Retire scripted task selection and record agent deferrals
      └─ 8iops/agent-gitops#1782
00:01 ◆ re8ch/service-backend#6064 Pair metering with the distinct namespace quota controller (#6062)
00:00 ◆ 8iops/agent-gitops#1796 Activate autonomous selection for zenith on R640
2026-12-28
23:58 ◆ re8ch/service-backend#6068 Review bounded KubeVirt Linux first-install profiles and operator access
23:55 ◆ 8iops/agent-gitops#1795 Activate autonomous selection for solaris on R640
23:50 ◆ 8iops/agent-gitops#1794 Activate autonomous selection for eclipse on R640
23:45 ◆ biziops/identity-gitops#715 Match an existing paid Siren subscription and Stripe invoice without creating payments
23:45 ◆ 8iops/agent-gitops#1793 Activate autonomous selection for aurora on R640
23:37 ◆ re8ch/service-backend#6070 Bind only the approved protected pilot label in the foundation inventory
23:36 ◆ re8ch/service-backend#6057 Bind digest-pinned Selkies desktops to isolated merchant profiles
23:35 ◆ siren-observer/observability-gitops#457 Validate fenced replay, current federation provenance and redacted failure evidence
23:35 ◆ 8iops/agent-gitops#1789 Share worker identities across discovery, review and verified GitHub delivery
23:25 ◆ 8iops/agent-gitops#1785 Promote distinct namespace quota fix to the exact tenant controller (#1784)
      ├─ re8ch/service-backend#6058
      └─ re8ch/service-backend#6064
23:19 ◆ re8ch/service-backend#6067 Identify Secretary semantic checks and fit publication within namespace quota
23:18 ◆ 8iops/agent-gitops#1782 Let agents judge issue intent and defer without reprocessing
23:18 ◆ siren-observer/secretary#11 Identify semantic probe requests to public JSON endpoints
23:11 ◆ siren-observer/observable-website#185 Show intervention tiers and check the public alerting heartbeat independently
23:11 ◆ 8iops/agent-gitops#1783 Add an isolated Selkies XFCE image with Chromium and private RFB
23:11 ◆ siren-observer/observability-gitops#455 Group sustained service impact and restore relay scheduling fallback
23:10 ◆ siren-observer/secretary#10 Record per-alert recovery and debounce semantic and peer checks
23:10 ◆ re8ch/service-backend#6063 Pin Secretary impact intake and semantic probes to published image
23:07 ◆ re8ch/service-backend#6058 Count distinct tenant namespaces for quota admission (#6056)
19:41 ◆ re8ch/Emprico#77 8i zenith repair for #76
19:31 ◆ re8ch/Emprico#75 Release the worker slot after a verified second rejection
19:15 ◆ re8ch/Emprico#73 Confirm successful repairs through the current GitHub merge receipt
19:14 ◆ 8iops/agent-gitops#1775 Require mobile CI and preserve device acceptance holds
19:09 ◆ 8iops/agent-gitops#1779 Enable mobile product dispatch for zenith only
19:07 ◆ re8ch/Emprico#71 Recheck worker integration on CI completion and trigger outcome collection
19:00 ◆ 8iops/agent-gitops#1777 Enable mobile product dispatch for solaris only
18:52 ◆ 8iops/agent-gitops#1771 Bind device operation repairs to the assigned worker pair
18:50 ◆ re8ch/Emprico#69 Recheck reviewed repairs and recover waiting PRs
18:50 ◆ 8iops/agent-gitops#1773 Recover stalled product drafts from verified review and CI outcomes
18:48 ◆ 8iops/agent-gitops#1769 Restore Zenith and Solaris control repository polling through Installer
18:42 ◆ re8ch/Emprico#67 Reconcile verified leaf repairs after merge and measure actual resolution
18:36 ◆ re8ch/Emprico#65 8i zenith repair for #64
14:57 ◆ 8iops/agent-gitops#1764 Enable independent GitHub App publishing for zenith only
14:45 ◆ 8iops/agent-gitops#1767 Use the attested incremental runtime for solaris only
14:35 ◆ 8iops/agent-gitops#1738 Reuse the attested AgentTown runtime for Python-only releases
14:00 ◆ 8iops/agent-gitops#1762 Enable independent GitHub App publishing for solaris only
13:59 ◆ re8ch/service-backend#6053 Pin the signed tenant platform image for namespace reconciliation
13:58 ◆ re8ch/service-backend#6051 Read canonical namespace policy and managed namespaces in Headlamp
13:49 ◆ re8ch/service-backend#6049 Remove deprecated Tenant namespace fields and preserve provisioning ownership
13:49 ◆ 8iops/agent-gitops#1756 Bind Coordinator comments and draft receipts to individual product workers
13:45 ◆ re8ch/service-backend#6048 Remove shared draft publisher and runner exception
13:45 ◆ re8ch/Emprico#63 Skip closed and PR-covered repairs in the owner queue
      └─ 8iops/agent-gitops#1760
13:44 ◆ 8iops/agent-gitops#1760 Skip repairs covered by a closing PR and release the owner slot
13:40 ◆ 8iops/agent-gitops#1758 Refresh product MCP tools between turns and renew rejected discovery leases
13:34 ◆ re8ch/Emprico#61 Attribute R640 delivery to the assigned agent Apps
      └─ 8iops/agent-gitops#1750
13:32 ◆ 8iops/agent-gitops#1750 Bind owner queue evidence to individual agent Apps
13:32 ◆ 8iops/agent-gitops#1753 Use each Centurion GitHub App for comments and verified draft publication
13:31 ◆ re8ch/service-backend#6045 (+1 repos) Remove retired controller entry points and guard against regressions
13:27 ◆ 8iops/agent-gitops#1748 Use Installer for named worker Apps on selected product repositories
13:18 ◆ 8iops/agent-gitops#1746 Restrict browser local network requests and add desktop return (#1739)
13:14 ◆ 8iops/agent-gitops#1745 Stabilize merchant session ownership across transient probe errors (#1743)
13:13 ◆ re8ch/service-backend#6043 Route Metricool A sign-in through an isolated relay port (#6042)
      └─ 8iops/agent-gitops#1744
13:12 ◆ 8iops/agent-gitops#1741 Give operators remote desktop and window controls (#1740)
13:11 ◆ 8iops/agent-gitops#1744 Add an isolated Metricool Google sign-in relay listener (#1742)
      └─ re8ch/service-backend#6042
12:48 ◆ re8ch/service-backend#6040 Pin the one-time workload classification verifier (#6038)
      └─ biziops/identity-gitops#712
12:44 ◆ biziops/identity-gitops#713 Classify only the two pinned workload mail checks
      ├─ re8ch/service-backend#6038
      └─ re8ch/service-backend#6039
12:34 ◆ re8ch/service-backend#6037 Retire the one-time mail check publisher and reject subject restoration
12:31 ◆ 8iops/agent-gitops#1737 Allow the YouTube account redirect only on the YouTube relay (#1736)
      └─ re8ch/service-backend#6005
12:21 ◆ re8ch/service-backend#6035 Pin the temporary two-agent mail check publisher (#6034)
      └─ biziops/identity-gitops#710
12:12 ◆ biziops/identity-gitops#711 Verify only the two existing Centurion workload mail bindings
      └─ re8ch/service-backend#6034
12:08 ◆ 8iops/agent-gitops#1733 Enable read-only peer replies to solaris only
12:06 ◆ re8ch/Emprico#59 8i solaris repair for #58
11:57 ◆ 8iops/agent-gitops#1731 Use private read-only ChatGPT turns for direct Zenith and Solaris questions
11:52 ◆ 8iops/agent-gitops#1726 Enable repair documentation lookup to zenith only
11:30 ◆ biziops/identity-gitops#709 Authorize a bounded two-way 8i inbox trial for Zenith and Solaris
11:29 ◆ re8ch/service-backend#6033 Limit the 8i peer trial publisher to the named supplier migration pair
      └─ biziops/identity-gitops#709
11:29 ◆ re8ch/Emprico#57 Finish peer-reviewed collector transformations through protected pull requests
11:23 ◆ 8iops/agent-gitops#1724 Enable repair documentation lookup to solaris only
11:19 ◆ re8ch/Emprico#55 Keep rejected attempts in history after a verified later merge closes the issue
11:15 ◆ 8iops/agent-gitops#1722 Preload Centurion images before rollout and restore failed workers from signed history
11:14 ◆ re8ch/service-backend#6031 Preload Centurion images on R640 before worker upgrades (#6029)
11:13 ◆ re8ch/Emprico#53 8i zenith repair for #52
11:12 ◆ 8iops/agent-gitops#1720 Enable independent public reference lookups during repair turns
10:17 ◆ 8iops/agent-gitops#1718 Enable scoped direct delivery support to zenith only
09:46 ◆ 8iops/agent-gitops#1716 Enable scoped direct delivery support to solaris only
09:26 ◆ 8iops/agent-gitops#1714 Support scoped GitHub App, Stalwart and direct agent handoffs
09:25 ◆ 8iops/agent-gitops#1615 8i solaris repair for #1610
09:25 ◆ 8iops/agent-gitops#1608 8i solaris repair for #1598
09:25 ◆ 8iops/agent-gitops#1607 8i zenith repair for #1597
09:20 ◆ re8ch/service-backend#6028 (+1 repos) Document merchant MCP batch inspection and operator handoff (#6025)
09:12 ◆ 8iops/agent-gitops#1710 Enable portfolio memory and scoped coordination to zenith only
09:03 ◆ 8iops/agent-gitops#1706 Keep portfolio threads and independent resource review queues across census runs
08:57 ◆ re8ch/service-backend#6026 Pin the verified Secretary watcher and retire the mounted module (#6024)
08:51 ◆ 8iops/agent-gitops#1699 Roll out read-only review context to solaris only
06:12 ◆ 8iops/agent-gitops#1701 Allow Centurion cold image pulls to finish before reporting health failure
05:53 ◆ 8iops/agent-gitops#1695 Roll out read-only review context to zenith only
05:44 ◆ 8iops/agent-gitops#1697 Keep corrective tests within the reported reproduction scope
05:37 ◆ re8ch/Emprico#51 Reject malformed collection timestamps before fetching records
05:27 ◆ 8iops/agent-gitops#1691 Expose the Comfy Catalog client as read-only review evidence
05:27 ◆ re8ch/Emprico#50 Record queue rejection reasons and verify maintainer corrections
05:21 ◆ 8iops/agent-gitops#1693 Roll out verified cached queue diagnostics to solaris only
05:13 ◆ 8iops/agent-gitops#1689 Roll out verified cached queue diagnostics to zenith only
04:59 ◆ 8iops/agent-gitops#1687 Restore the last running pair image if the registry pull remains blocked
04:35 ◆ 8iops/agent-gitops#1685 Deploy verified queue diagnostics bindings
04:26 ◆ 8iops/agent-gitops#1683 Bind each product to its reviewed queue diagnostics workflow
04:18 ◆ 8iops/agent-gitops#1681 Diagnose skipped repairs and verify maintainer corrections
04:07 ◆ re8ch/Emprico#47 Link a verified standalone repair to the claimed Issue on merge
04:00 ◆ re8ch/Emprico#45 Reconcile Issue status from ordered GitHub events
03:55 ◆ re8ch/Emprico#44 8i zenith repair for #43
03:51 ◆ 8iops/agent-gitops#1679 Recover once from a timed out Docker readiness probe
03:47 ◆ re8ch/Emprico#42 Collect verified deliveries after successful validation
03:42 ◆ re8ch/Emprico#39 Validate interrupted transfers in historical task reports
03:40 ◆ re8ch/Emprico#40 8i solaris repair for #35
03:29 ◆ re8ch/Emprico#37 Verify automated claim references during a solver transfer
03:15 ◆ 8iops/agent-gitops#1677 Deploy verified transfer workflow bindings
03:01 ◆ 8iops/agent-gitops#1675 Bind each product to its reviewed transfer workflow
02:54 ◆ 8iops/agent-gitops#1673 Verify GitHub claim references when transferring stalled orders
02:26 ◆ 8iops/agent-gitops#1669 Record concurrent scan requests without losing pagination counts
02:18 ◆ 8iops/agent-gitops#1667 Deploy native solution and review schemas for the owner pair
02:05 ◆ 8iops/agent-gitops#1665 Use native structured responses for multi-file repair and review
01:50 ◆ re8ch/Emprico#34 Collect signed delivery receipts and retain prior attempts
01:44 ◆ 8iops/agent-gitops#1663 Pin three separate workflow pins for the existing owner pair
01:33 ◆ 8iops/agent-gitops#1661 Bind each product wake to its own reviewed dispatch workflow
01:30 ◆ re8ch/Emprico#27 8i zenith repair for #5
01:27 ◆ re8ch/Emprico#22 8i solaris repair for #20
01:14 ◆ 8iops/agent-gitops#1659 Distinguish duplicate submission defects from duplicate tickets
01:02 ◆ 8iops/agent-gitops#1657 Pin one-shot delivery wakeups for the existing owner pair
00:58 ◆ re8ch/service-backend#6022 Wake protected receipt verification from one authenticated signal
00:52 ◆ 8iops/agent-gitops#1655 Wake verified draft delivery once per signed handoff
00:23 ◆ 8iops/agent-gitops#1653 Pin redacted worker diagnostics on the existing owner pair
00:23 ◆ 8iops/agent-gitops#1645 Prevent random node keys from tripping the cloud sign-out test
00:12 ◆ 8iops/agent-gitops#1651 Create the census parent before the worker subpath is mounted
00:07 ◆ 8iops/agent-gitops#1649 Transfer an expired unanswered order once and record worker failures
2026-12-27
23:59 ◆ 8iops/agent-gitops#1647 Enable the daily read-only portfolio census on Zenith
23:51 ◆ re8ch/service-backend#6017 Verify signed delivery receipts before creating product drafts
      └─ 8iops/agent-gitops#1641
23:50 ◆ re8ch/service-backend#6015 Isolate four merchant HTTPS relay ports for Mihomos (#6014)
23:49 ◆ 8iops/agent-gitops#1643 Run a bounded daily inventory on Zenith without account access
23:34 ◆ re8ch/service-backend#6018 Deploy the record-only watcher with an immutable module pin (#6013)
23:34 ◆ 8iops/agent-gitops#1641 Bind opt-in central draft delivery to signed peer receipts
23:32 ◆ re8ch/service-backend#6012 Publish the standalone Secretary watcher for the readiness rollout (#6011)
23:30 ◆ 8iops/agent-gitops#1639 Constrain merchant social tunnels by listener and visible TLS SNI
      └─ re8ch/service-backend#6005
23:17 ◆ 8iops/agent-gitops#1637 Classify merchant browser health on read-only observe
23:16 ◆ re8ch/service-backend#6006 Scope merchant social HTTPS to Mihomos node-local (#6005)
23:15 ◆ 8iops/agent-gitops#1636 Observe authorized merchant account health in bounded batches
      └─ re8ch/service-backend#5969
23:10 ◆ siren-observer/observable-website#183 Show recorded events separately from active service alerts
23:10 ◆ re8ch/Emprico#31 Report CI awaiting workflow approval after automated PR delivery
23:02 ◆ siren-observer/observability-gitops#453 Activate record-only routing by clearing the legacy base reference
22:57 ◆ re8ch/Emprico#29 Reconcile missing dispatch and verified product deliveries
22:55 ◆ 8iops/agent-gitops#1633 Recover missed dispatch and reconcile signed peer deliveries
22:54 ◆ re8ch/service-backend#6010 Sync Secretary readiness evidence with upstream (#6008)
      └─ siren-observer/secretary#8
22:53 ◆ siren-observer/observability-gitops#452 Limit routing ownership handoff to the existing receiver catalog
22:51 ◆ siren-observer/observability-gitops#451 Verify loaded node routing through the read-only observer
22:49 ◆ siren-observer/observability-gitops#450 Route informational and node-only signals to Secretary without paging
22:46 ◆ siren-observer/secretary#8 Keep node readiness observations informational
22:36 ◆ re8ch/Emprico#26 Retain peer feedback and audit one bounded revision
22:30 ◆ 8iops/agent-gitops#1631 Roll out bounded feedback on the existing owner pair
22:21 ◆ 8iops/agent-gitops#1629 Carry public plans and peer feedback into one fenced corrective pass
22:05 ◆ 8iops/agent-gitops#1627 Activate the paired product workers with independent review
22:04 ◆ 8iops/agent-gitops#1626 Correct stale canvas mouse button edges and add remote tab cycling
      └─ re8ch/service-backend#5969
21:57 ◆ re8ch/Emprico#24 Select unclaimed product issues and require cross-worker review before draft delivery
21:56 ◆ 8iops/agent-gitops#1623 Coordinate natural-language product work and require a separate reviewer
21:37 ◆ re8ch/service-backend#6004 Deliver the reviewed merchant quota on the existing Kyverno policy (#6003)
21:25 ◆ 8iops/agent-gitops#1621 Enable product dispatch and bounded owner lease checks for Zenith and Solaris
21:17 ◆ re8ch/Emprico#21 Run scoped product repairs with single-attempt testing and seven-day evidence
21:16 ◆ 8iops/agent-gitops#1619 Bound product repair dispatch and retain seven days of execution evidence
21:14 ◆ 8iops/agent-gitops#1617 Allow Chromium to initialize a writable private configuration directory
21:05 ◆ re8ch/service-backend#6002 Deliver headed merchant workspaces through tenant deployments
20:59 ◆ 8iops/agent-gitops#1614 Check Chromium namespaces before opening merchant profiles
20:56 ◆ 8iops/agent-gitops#1612 Align exact Stagehand release context with the desktop bridge
      └─ re8ch/service-backend#5999
20:54 ◆ 8iops/agent-gitops#1604 Stream authenticated operator desktops over workspace mTLS
      └─ re8ch/service-backend#5969
20:53 ◆ re8ch/service-backend#6001 Permit observed sign-in and storefront origins per merchant account (#6000)
20:51 ◆ 8iops/agent-gitops#1609 Wake dispatch on approved labels and R640 worker receipts
20:48 ◆ 8iops/agent-gitops#1603 Connect Stagehand to private headed Chrome desktops
20:47 ◆ 8iops/agent-gitops#1605 Release a non-root Chromium desktop with local RFB and CDP
20:37 ◆ re8ch/service-backend#5995 feat(plugins): 注册六渠道离线宣发插件并验证到期执行
20:32 ◆ 8iops/agent-gitops#1599 Enable owner repair loops on Zenith and Solaris
20:23 ◆ re8ch/service-backend#5998 Restore observed first-render assets per merchant workspace (#5997)
20:22 ◆ 8iops/agent-gitops#1595 Coordinate bounded R640 repairs with isolated checks and signed draft PRs
20:01 ◆ 8iops/agent-gitops#1591 Restore the two owner workers on the repaired revision
19:56 ◆ re8ch/service-backend#5994 Allow exact JD and Admitad TLS sign-in redirects
19:55 ◆ 8iops/agent-gitops#1593 Resolve merchant PKCE start through the fixed PG Identity issuer
      └─ re8ch/service-backend#5969
19:46 ◆ 8iops/agent-gitops#1589 Drain the two unready Centurion revisions with retained volumes
19:34 ◆ 8iops/agent-gitops#1587 Restore private modes after volume mount and reject mixed release inputs
19:31 ◆ re8ch/service-backend#5992 Isolate merchant workspace navigation and operator control
19:31 ◆ 8iops/agent-gitops#1585 Toggle repository scope on existing fleet installations
19:28 ◆ 8iops/agent-gitops#1583 Provide a single PG Identity merchant portal and account-scoped MCP
      └─ re8ch/service-backend#5969
19:21 ◆ 8iops/agent-gitops#1579 Verify fleet repository scope with the enterprise installer
19:19 ◆ 8iops/agent-gitops#1581 Enable two isolated work-order lanes on the reviewed runtime
19:09 ◆ 8iops/agent-gitops#1573 Isolate owner work orders for two native agents
17:08 ◆ re8ch/service-backend#5985 Preserve existing board synchronization during confirmed credit failures (#5979)
16:56 ◆ re8ch/service-backend#5987 Constrain merchant host-identity egress to PG TLS SNI
16:42 ◆ re8ch/service-backend#5978 Raise re8ch managed endpoint limit to seven
16:28 ◆ re8ch/service-backend#5983 Classify confirmed Workspace Agent credit failures (#5979)
16:19 ◆ re8ch/service-backend#5981 Retry temporary Workspace Agent trigger conflicts with the original receipt (#5979)
16:18 ◆ 8iops/agent-gitops#1570 Run Hive inbox and work orders with an independent Antigravity worker
15:56 ◆ re8ch/service-backend#5971 Prepare private Stagehand transport and tenant network controls
15:49 ◆ 8iops/agent-gitops#1567 Render isolated browser and Stagehand backends under re8ch
      └─ re8ch/service-backend#5959
15:45 ◆ 8iops/agent-gitops#1569 Publish merchant Stagehand dependencies independently of service code
      └─ re8ch/service-backend#5969
15:33 ◆ re8ch/service-backend#5972 Register and verify the private merchant pair through the Catalog API
      ├─ 8iops/agent-gitops#1565
      └─ 8iops/agent-gitops#1563
15:32 ◆ 8iops/agent-gitops#1563 Provide one-account Stagehand MCP and delegated OpenAPI routes
      └─ re8ch/service-backend#5969
15:31 ◆ 8iops/agent-gitops#1565 Validate one fixed TLS upstream per merchant Catalog entry
      └─ re8ch/service-backend#5969
15:29 ◆ biziops/identity-gitops#707 Guard per-account native merchant prebinding with verified supplier receipts
      └─ re8ch/service-backend#5969
11:37 ◆ 8iops/agent-gitops#1561 Align merchant pair with verified optional retirement binding
      └─ re8ch/service-backend#5959
11:24 ◆ 8iops/agent-gitops#1559 Drop retired model inputs after ownership transfer
      └─ re8ch/service-backend#5959
11:14 ◆ 8iops/agent-gitops#1557 Transfer inherited model selector ownership on merchant pair
      └─ re8ch/service-backend#5959
11:00 ◆ 8iops/agent-gitops#1555 Clear bootstrap-owned merchant model credential references
      └─ re8ch/service-backend#5959
10:44 ◆ re8ch/service-backend#5968 Provide signed Stagehand observations and operator takeover
10:42 ◆ 8iops/agent-gitops#1553 Remove model key from the private merchant consoles
      └─ re8ch/service-backend#5959
10:23 ◆ re8ch/service-backend#5966 Constrain merchant launcher to one model-selected action
10:21 ◆ 8iops/agent-gitops#1551 Select merchant action controller and allow CephFS remount time
      └─ re8ch/service-backend#5959
09:58 ◆ re8ch/service-backend#5964 Use Stagehand chat completions for the private merchant launcher
09:57 ◆ 8iops/agent-gitops#1549 Mount merchant console v2 on the existing browser pair
      ├─ re8ch/service-backend#5959
      └─ re8ch/service-backend#5963
09:34 ◆ re8ch/service-backend#5962 Bound merchant rollout access to two existing deployments
09:33 ◆ 8iops/agent-gitops#1547 Restore registry pulls for the private merchant pair
      └─ re8ch/service-backend#5959
00:49 ◆ re8ch/service-backend#5960 Private merchant consoles with per-account CephFS and human takeover (#5959)
00:38 ◆ pillars-infra/cluster-website#116 Serve live packets through the RE8CH gateway and private hub
00:38 ◆ pillars-infra/network-gitops#684 Publish live packets to the in-cluster hub
00:17 ◆ re8ch/service-backend#5958 Align portfolio author checks with owner identity (#5957)
00:08 ◆ re8ch/service-backend#5956 Skip deleted refs before agent dispatch (#5955)
00:06 ◆ re8ch/service-backend#5954 Coordinate shared portfolio events without duplicating active work (#5952)
2026-12-26
23:58 ◆ 8iops/agent-gitops#1545 Transfer only the two existing Steel trial objects to steady-state delivery (#1544)
      └─ re8ch/service-backend#5950
23:42 ◆ re8ch/service-backend#5951 Initialize private Steel pair with network policy first (#5950)
      └─ 8iops/agent-gitops#1543
23:23 ◆ re8ch/service-backend#5949 Bootstrap exact Steel trial release access (#5948)
      ├─ 8iops/agent-gitops#1543
      └─ 8iops/agent-gitops#1542
23:21 ◆ 8iops/agent-gitops#1543 Qualify isolated Steel browser pair with startup CDP checks
      └─ re8ch/service-backend#5948
23:16 ◆ siren-observer/observability-gitops#449 Promote signed portfolio webhook controller (#448)
      └─ re8ch/service-backend#5947
23:08 ◆ re8ch/service-backend#5947 Bind signed GitHub events to dedicated portfolio channels (#5946)
22:38 ◆ re8ch/service-backend#5945 Keep cloud project coordination in ChatGPT by default (#5944)
22:19 ◆ re8ch/service-backend#5943 Support scoped private context for cloud project collaboration (#5942)
21:41 ◆ re8ch/service-backend#5941 Wait for asynchronous Coordinator consultation receipts (#5940)
21:32 ◆ siren-observer/observable-website#178 Measure consented pricing selections and verify anonymous User Hub arrivals
21:31 ◆ siren-observer/observable-website#180 Separate QA pricing traffic and coordinate pageview consent
21:26 ◆ re8ch/service-backend#5938 Preserve complete Antigravity answers for Coordinator review (#5937)
21:07 ◆ re8ch/service-backend#5936 Delegate optional cloud reviews from both Coordinators to Antigravity (#5935)
20:34 ◆ re8ch/service-backend#5932 Keep one project thread per GitHub item and verify scoped code proposals (#5931)
19:06 ◆ re8ch/service-backend#5925 Enable scoped native Codex Cloud dispatch for Coordinators (#5924)
18:35 ◆ siren-observer/observability-gitops#447 Route signed product pushes and maintain repo hooks (#446)
      └─ re8ch/service-backend#5920
18:30 ◆ re8ch/service-backend#5920 Enable signed push wakeups and independent matching for both installations (#5919)
18:05 ◆ re8ch/service-backend#5915 Refresh five Headlamp selector parser lockfiles (#5914)
17:52 ◆ siren-observer/observability-gitops#445 Promote bounded product discussion handoffs (#444)
      └─ re8ch/service-backend#5913
17:44 ◆ re8ch/service-backend#5913 Coordinate two private product hubs through bounded shared discussion turns (#5912)
17:41 ◆ pillars-infra/public-edge-manager#216 Align PyYAML 6.0.5 with the locked test dependencies
17:32 ◆ siren-observer/observability-gitops#443 Promote scoped coordinator event routing (#442)
      └─ re8ch/service-backend#5903
17:30 ◆ siren-observer/observable-website#58 chore(deps): bump undici and miniflare in /github-feed
17:29 ◆ 8iops/agent-gitops#1389 Require anonymous HTTPS body digests in lifecycle evidence
17:27 ◆ pillars-infra/network-gitops#445 Publish an independent digest-locked Cilium component candidate
17:26 ◆ pillars-infra/cluster-website#32 build(deps): bump actions/setup-node from 4.4.0 to 7.2.0
17:25 ◆ siren-observer/observable-website#33 Bump actions/setup-node from 4.4.0 to 7.2.0
17:25 ◆ re8ch/tool-distribution#36 Define portable versioned MCP Connect contract
17:24 ◆ re8ch/service-backend#5903 Coordinate product work from scoped GitHub evidence (#5902)
17:16 ◆ re8ch/service-backend#5901 Verify unattended product alignment from authenticated issue events (#5900)
16:41 ◆ re8ch/service-backend#5898 Map tool-chain Sentry frames to native GitHub source
16:31 ◆ re8ch/service-backend#3264 Archive and validate the completed 48-PR transaction backfill
16:30 ◆ siren-observer/observability-gitops#441 Promote scoped alignment MCP routes and duplicate suppression (#440)
      └─ re8ch/service-backend#5897
16:25 ◆ pillars-infra/public-edge-manager#120 chore(deps): bump matplotlib from 3.10.7 to 3.11.2
      └─ re8ch/service-backend#3287
16:23 ◆ biziops/identity-gitops#85 fix: retry transient Kubernetes adoption reads
      └─ re8ch/service-backend#3120
16:22 ◆ re8ch/service-backend#5897 Bind product alignment MCP calls to enterprise app installations (#5895)
16:21 ◆ bifurcate-systems/bifurcate#21 Package an experimental, digest-pinned Bifurcate Helm chart
16:20 ◆ pillars-infra/public-edge-manager#119 chore(deps): bump pytest from 8.4.2 to 9.2.0
      └─ re8ch/service-backend#3287
16:20 ◆ siren-observer/observable-website#177 (+2 repos) chore(deps): bump actions/dependency-review-action from 4.9.0 to 5.0.1
16:18 ◆ pillars-infra/connectool#61 Add an opt-in publisher for validated marketplace contracts
16:17 ◆ motor-muscle-sim/motor-muscle-sim#16 Target anatomical left joints in concentrated failure simulations
16:17 ◆ pillars-infra/cluster-website#24 build(deps-dev): bump qs from 6.16.0 to 6.17.2
16:17 ◆ siren-observer/observable-website#23 Bump qs from 6.16.0 to 6.17.2
16:17 ◆ pillars-infra/advanced-fabrics-core#112 chore(deps): bump the actions group across 1 directory with 6 updates
16:16 ◆ re8ch/service-backend#5896 Bound cloud alignment retries and validate run identity (#5894)
16:15 ◆ bifurcate-systems/bifurcate#20 Reject unauthenticated writes when no token is configured
16:15 ◆ biziops/brand-assets#109 Add Penrose colorways and accessible cycle controls
16:10 ◆ biziops/identity-gitops#701 Align payment and Commerce conformance digests after sandbox discovery
16:07 ◆ biziops/catalog#168 Restore service directory after sign-in and across organizations
16:06 ◆ siren-observer/observability-gitops#439 Preserve eight active federation slots (#438)
16:06 ◆ biziops/identity-gitops#699 Discover the Nile sandbox through Payment Registry (#698)
16:04 ◆ re8ch/service-backend#5893 Stage verified Nile transport bindings and HTTPS image (#5892)
15:59 ◆ siren-observer/observability-gitops#437 Enable product alignment on the federation controller (#436)
      └─ re8ch/service-backend#5891
15:55 ◆ pillars-infra/cluster-website#113 build(deps): reconcile dotenv 18.0.5 with current main
15:55 ◆ siren-observer/observable-website#176 build(deps): reconcile dotenv 18.0.5 and Wrangler 4.175.0 with current main
15:51 ◆ biziops/identity-gitops#44 research: establish identity v1 user experience baseline
      └─ re8ch/service-backend#3120
15:51 ◆ pillars-infra/cluster-website#14 build(deps-dev): bump wrangler from 4.142.0 to 4.175.0 in the routine-version-updates gro…
15:50 ◆ re8ch/service-backend#5891 Route signed product events to isolated alignment channels (#5890)
15:50 ◆ biziops/catalog#48 ci: report served CSP and fit Catalog verification in its timeout
      └─ re8ch/service-backend#3147
15:48 ◆ pillars-infra/cluster-website#11 (+1 repos) Bump cos-nodejs-sdk-v5 from 2.16.0-beta.9 to 3.0.0
      └─ re8ch/service-backend#3268
15:41 ◆ pillars-infra/cluster-website#7 (+1 repos) Bump actions/checkout from 4.4.0 to 7.0.1
      └─ re8ch/service-backend#3267
15:40 ◆ re8ch/service-backend#5889 ci: verify Pillars and Strata cloud alignment channels (#5888)
15:40 ◆ 8iops/codex-cloud-tenant-plugins#9 chore(deps): bump actions/checkout from 4.4.0 to 7.0.1
      └─ re8ch/service-backend#3275
15:38 ◆ biziops/identity-gitops#697 Lock Commerce Nile route and handler in billing source inventory
15:34 ◆ biziops/identity-gitops#695 Commerce: add opt-in TRON Nile USDT test top-ups
15:29 ◆ biziops/catalog#166 Organization-first Catalog with explicit billing boundaries
15:25 ◆ re8ch/service-backend#5873 Stage isolated Nile payment workloads and test wallet bindings
15:09 ◆ re8ch/service-backend#5887 Roll out Stalwart management diagnostics on the active Cloud Platform deployment
15:04 ◆ asymmachine/tangle-body#28 縮小驅動單元的尺度分析：能不能走向人工肢體 (#26)
14:54 ◆ re8ch/service-backend#5885 Identify the failed Stalwart management phase without exposing provider text
14:35 ◆ biziops/catalog#164 Switch organization inside Catalog service reports
14:32 ◆ re8ch/service-backend#5883 Verify Atlantic mail job freshness and public recipient handling
14:25 ◆ biziops/catalog#162 Show cluster resource symbols separately from cost accounts
14:16 ◆ biziops/identity-gitops#541 Verify native ledger settlement replay and reconciliation
14:11 ◆ re8ch/service-backend#5881 Provision 20 separate Stalwart users on the ten staged domains
14:10 ◆ biziops/catalog#160 Break down Catalog flows by resource class
13:28 ◆ biziops/identity-gitops#693 Gate two pending 8i read bindings on reviewed runtime and controller evidence (#565)
      └─ 8iops/agent-gitops#1539
13:27 ◆ 8iops/agent-gitops#1539 Pin Re8ch read bindings in the 8i runtime and invocation controller
      └─ biziops/identity-gitops#565
13:27 ◆ re8ch/service-backend#5877 Adopt the existing Headlamp Birfucate plugin ConfigMap through bounded SSA
13:25 ◆ biziops/identity-gitops#692 Stage Re8ch 8i bindings and gate delegated reads on current authority (#565)
13:20 ◆ biziops/identity-gitops#691 Import verified Bifurcate 0.6.0 with Ledger collection disabled
13:19 ◆ re8ch/service-backend#5879 Stage ten independent domains in Atlantic Stalwart
13:18 ◆ biziops/identity-gitops#690 Approve only the two contracted Re8ch 8i audiences through a verified supplier (#565)
13:10 ◆ biziops/identity-gitops#689 Check Re8ch 8i installation prerequisites without changing subscriptions (#565)
13:08 ◆ biziops/identity-gitops#679 统一 5 个美元套餐条目，核对 31 项人民币目录计量价格
13:08 ◆ biziops/identity-gitops#680 Verify resource self-use and cross-organization Credit settlement in GnuCash
13:08 ◆ biziops/identity-gitops#681 Add operator-only admin Credit validation with idempotent reversal
13:08 ◆ biziops/bifurcate#24 Prepare Bifurcate collector 0.6.0
12:57 ◆ re8ch/service-backend#5875 Open Catalog resource loop from Headlamp and Bifurcate
12:49 ◆ biziops/catalog#158 Show the resource loop in Catalog service reports
12:41 ◆ biziops/identity-gitops#688 Settle actual platform costs from re8ch to admin once per closed day
12:40 ◆ strata-silica/storage-gitops#251 Bind one pinned GCS → R2 → S3 relay with independent readback
12:34 ◆ biziops/identity-gitops#686 Show root costs for platform-bifurcate on Catalog wallet read
12:29 ◆ strata-silica/storage-gitops#249 Confirm GCS media denial with a same-token metadata check
```

## 各仓库合并数

| 仓库 | 合并 |
| --- | ---: |
| [8iops/agent-gitops](https://github.com/8iops/agent-gitops/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 318 |
| [re8ch/service-backend](https://github.com/re8ch/service-backend/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 148 |
| [biziops/identity-gitops](https://github.com/biziops/identity-gitops/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 73 |
| [re8ch/Emprico](https://github.com/re8ch/Emprico/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 40 |
| [pillars-infra/cluster-website](https://github.com/pillars-infra/cluster-website/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 36 |
| [siren-observer/observability-gitops](https://github.com/siren-observer/observability-gitops/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 27 |
| [siren-observer/observable-website](https://github.com/siren-observer/observable-website/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 26 |
| [biziops/catalog](https://github.com/biziops/catalog/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 22 |
| [pillars-infra/network-gitops](https://github.com/pillars-infra/network-gitops/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 20 |
| [biziops/bifurcate](https://github.com/biziops/bifurcate/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 13 |
| [biziops/brand-assets](https://github.com/biziops/brand-assets/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 10 |
| [pillars-infra/among-clusters](https://github.com/pillars-infra/among-clusters/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 10 |
| [anysiteonearth/anysiteonearth](https://github.com/anysiteonearth/anysiteonearth/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 9 |
| [bifurcate-systems/bifurcate](https://github.com/bifurcate-systems/bifurcate/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 9 |
| [pillars-infra/advanced-fabrics-core](https://github.com/pillars-infra/advanced-fabrics-core/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 7 |
| [pillars-infra/public-edge-manager](https://github.com/pillars-infra/public-edge-manager/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 7 |
| [pillars-infra/among-clusters-website](https://github.com/pillars-infra/among-clusters-website/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 6 |
| [pillars-infra/public-edge-website](https://github.com/pillars-infra/public-edge-website/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 6 |
| [8iops/stalwart-agent-tools](https://github.com/8iops/stalwart-agent-tools/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 5 |
| [pillars-infra/headlamp-birfucate](https://github.com/pillars-infra/headlamp-birfucate/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 5 |
| [siren-observer/secretary](https://github.com/siren-observer/secretary/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 5 |
| [strata-silica/storage-gitops](https://github.com/strata-silica/storage-gitops/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 5 |
| [8iops/codex-cloud-tenant-plugins](https://github.com/8iops/codex-cloud-tenant-plugins/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 4 |
| [biziops/browser](https://github.com/biziops/browser/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 4 |
| [motor-muscle-sim/motor-muscle-sim](https://github.com/motor-muscle-sim/motor-muscle-sim/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 4 |
| [pillars-infra/advanced-fabrics-website](https://github.com/pillars-infra/advanced-fabrics-website/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 4 |
| [pillars-infra/connectool](https://github.com/pillars-infra/connectool/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 4 |
| [re8ch/tool-distribution](https://github.com/re8ch/tool-distribution/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 4 |
| [8iops/re8ch-plugin](https://github.com/8iops/re8ch-plugin/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 3 |
| [asymmachine/newMath](https://github.com/asymmachine/newMath/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 3 |
| [asymmachine/tangle-body](https://github.com/asymmachine/tangle-body/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 3 |
| [pillars-infra/.github](https://github.com/pillars-infra/.github/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 3 |
| [pillars-infra/headlamp-public-edge](https://github.com/pillars-infra/headlamp-public-edge/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 3 |
| [re8ch/agent-town](https://github.com/re8ch/agent-town/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 3 |
| [8iops/.github](https://github.com/8iops/.github/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [8iops/qwen-tenant-marketplace](https://github.com/8iops/qwen-tenant-marketplace/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [8iops/subscription-allocator](https://github.com/8iops/subscription-allocator/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [anysiteonearth/.github](https://github.com/anysiteonearth/.github/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [asymmachine/.github](https://github.com/asymmachine/.github/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [bifurcate-systems/.github](https://github.com/bifurcate-systems/.github/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [biziops/.github](https://github.com/biziops/.github/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [biziops/account-books](https://github.com/biziops/account-books/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [biziops/hotcheck](https://github.com/biziops/hotcheck/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [garageband-mcp/.github](https://github.com/garageband-mcp/.github/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [garageband-mcp/garageband-mcp](https://github.com/garageband-mcp/garageband-mcp/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [helio-logistics/.github](https://github.com/helio-logistics/.github/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [helio-logistics/space-mining-stage](https://github.com/helio-logistics/space-mining-stage/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [motor-muscle-sim/.github](https://github.com/motor-muscle-sim/.github/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [pillars-infra/advanced-fabrics-api](https://github.com/pillars-infra/advanced-fabrics-api/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [pillars-infra/advanced-fabrics-conformance](https://github.com/pillars-infra/advanced-fabrics-conformance/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [pillars-infra/advanced-fabrics-docs](https://github.com/pillars-infra/advanced-fabrics-docs/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [pillars-infra/advanced-fabrics-examples](https://github.com/pillars-infra/advanced-fabrics-examples/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [pillars-infra/advanced-fabrics-spec](https://github.com/pillars-infra/advanced-fabrics-spec/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [pillars-infra/headlamp-advanced-fabric](https://github.com/pillars-infra/headlamp-advanced-fabric/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [pillars-infra/headlamp-mihomos-cluster](https://github.com/pillars-infra/headlamp-mihomos-cluster/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [pillars-infra/mihomos-cluster](https://github.com/pillars-infra/mihomos-cluster/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [re8ch/.github](https://github.com/re8ch/.github/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [re8ch/headlamp-flux-static-github-ops](https://github.com/re8ch/headlamp-flux-static-github-ops/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [seeisbelieving/.github](https://github.com/seeisbelieving/.github/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [seeisbelieving/director-engines](https://github.com/seeisbelieving/director-engines/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [siren-observer/.github](https://github.com/siren-observer/.github/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
| [strata-silica/.github](https://github.com/strata-silica/.github/pulls?q=is%3Apr+is%3Amerged+sort%3Aupdated-desc) | 2 |
