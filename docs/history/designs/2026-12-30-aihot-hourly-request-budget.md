# AI HOT 采集的客户端小时预算（aihot-hourly-request-budget）

- Status: implemented
- Created: 2026-12-30
- Last updated: 2026-12-30

现行规则在 `docs/operations/aihot-invisible-upstream.md`（「传输与配额」）与 `config/sources.yaml` 的 `rate_limit`，本文只记录为什么这样做。

## Problem and evidence

上游在 OpenAPI（`/openapi-v1.json`）与 `/api/v1/agent` 里公布的规则（2026-12-30 复核）：开放 API、RSS、公开 Markdown 与月报 CSV 共用每 IP 每小时 150 次；超出后这个地址被暂停访问 1 小时（566/567，无 `Retry-After`）；同一 IP 每分钟超过约 60 次回 429（带 `Retry-After`）。

本项目的 lane 计划有 173 个请求，以前在约 35 秒内全部发出。证据：

- 2026-12-09 期 23 个、2026-12-27 期 11 个、2026-12-29 期 20 个 lane 失败，错误全是 `HttpRetryError: … status=567`；
- 2026-12-29 期的 freeze（补采前的那份）：前 153 个 lane 成功（同一小时里还有几次手工探测），之后每 10 秒 3 个失败——`HttpClient` 对 567 重试 3 次，每个失败 lane 白发 3 个请求；
- 失败的不是随机一批：lane 顺序按配置专题顺序固定，daily 与 hot 排在最后，所以每期都丢同一批，而且每次超限都让本机地址被封 1 小时。

## Goals and non-goals

要做到：

- 173 个 lane 每期都采到，不再触发上游的封禁；
- selected、daily、hot 永远在第一小时的预算内；
- 补采、重采、resume 自动遵守同一份预算；
- 全部可配置、可关闭。

不做：不砍 lane、不改 lane 的查询与参数；不改 freeze、台账、发布门的格式；不改上游规则；不做多地址采集。

## Constraints and invariants

- 冻结 run 不可变：lane 计划顺序变化会让 `lane_plan_hash` 变化，已冻结的未发布 run 重采时报 stale-run 错误，与既有的「配置变更后新建 run」规则一致；
- 单 lane 失败不影响已成功的 lane，全部失败仍是 provider 级失败；
- 发布门对 freeze 与 ledger sidecar 的校验不变（没有新增字段）；
- 预算属于本机地址而不是 run：同一小时内的补采、resume、手工工具共用一份。

## Proposed design

采集器在客户端镜像上游配额（`briefing_skill/adapters/aihot.py::_HourlyRequestBudget`）：

1. **顺序**：selected → daily → hot → 关键词 lane（关键词 lane 的相对顺序不变）。系统 lane 的 boost 为 0，候选去重与排序规则不受顺序影响；
2. **记账**：`HttpClient.get` 新增 `before_request` 钩子，每次真正发请求（含重试、304 重取）之前调用；采集器在钩子里按滚动小时计数并把时间戳持久化到 `source_state` 的 `aihot:request_log`；
3. **预算**：每小时只用 `hourly_request_limit - hourly_reserve` 个名额（默认 150 − 5），余量留给不经过采集器的手工探测；每分钟不超过 `per_minute_limit`（默认 55）；
4. **等待**：超出预算的 lane 等最早的请求满一小时后再发，累计等待不超过 `overflow_wait_minutes`（默认 65）；
5. **封禁**：`HttpClient.get` 新增 `no_retry_statuses`，566/567 第一次就交回采集器；采集器记 `blocked_until`，当前 lane 记 `AIHotQuotaBlocked`，剩余 lane 记「lane not attempted」，同一小时内之后的采集在封禁解除前不再发请求；
6. **放弃**：等待会超过允许时长时，剩余 lane 记 `AIHotQuotaExceeded … (lane not attempted)`。

## Compatibility and migration

- `config/sources.yaml` 新增 `rate_limit`，缺省时代码内置同样的默认值；`hourly_request_limit: 0` 关闭镜像，回到旧行为；
- `source_state` 新增键 `aihot:request_log`，只保留最近一小时；
- 已归档的 run 不受影响；2026-12-29 期及之前 freeze 末尾的 `status=567` 是旧做法留下的历史状态。

## Failure, recovery, and rollback

- 上游仍回 566/567（比如采集前同一小时被手工探测用光）：不重试、不再发请求，系统 lane 已在最前；过一小时后用同一采集器调用补采；
- 预算用尽且等不到：剩余 lane 失败但不发请求，Radar 减量照常；
- 时长：AI HOT 采集从约 1 分钟变成约 62 分钟（145 个请求按 55/分钟约 2.6 分钟发完，其余 28 个等窗口释放）。采集阶段的总时长仍由最慢的来源决定（YeeKal 通常 75–99 分钟），采集框架没有单采集器超时；
- 回滚：`hourly_request_limit: 0`，或调大 `overflow_wait_minutes` / `hourly_reserve`。

## Verification

- `tests/test_aihot_adapter_lanes.py`：系统 lane 前置；超预算 lane 等滚动一小时后成功且请求台账只留最近一小时；每分钟限速；等待超限时剩余 lane 不发请求并记错，同小时的另一个 run 也不发请求；上游 567 不重试、剩余 lane 不发请求、`blocked_until` 持久化并约束后续 run；预算可关闭；余量生效；
- `tests/test_http.py`：`before_request` 在每次重试前各调用一次、可以拒绝发送；`no_retry_statuses` 让 566/567 第一次就返回（httpx 与 requests 两种传输）；
- 首次真实运行是 2026-12-31 07:00 的定时简报：核对 freeze 为 173 个 lane / 0 错误，末尾 lane 的 `retrieved_at` 比系统 lane 晚约 1 小时，日志里有 `AI HOT hourly budget used` 的等待记录。

## Documentation impact

- `docs/operations/aihot-invisible-upstream.md`：传输与配额、lane 顺序、失败与降级；
- `SKILL.md`「AI HOT（不可见上游）」的连接器行为；
- `config/sources.yaml` 的 `rate_limit` 与注释；
- `docs/README.md` 的已实现设计索引。

## Decision log

- 2026-12-30 用户要求「AI HOT lane 需要优化以满足超过 150 次的情况」：选择在客户端镜像配额并等待窗口释放，而不是砍 lane——要的是 173 个 lane 都采到。
- 按滚动小时等待自己最早的请求：上游没有公布窗口类型，滚动是最保守的假设，对固定窗口同样安全；不采用「等一会儿再探测一次」的做法，因为上游计数仍满时的那次请求本身就是超限，会触发 1 小时封禁。
- 余量 5：2026-12-29 那次前 153 个成功，说明同一小时里不经过采集器的手工请求也计数。
- 每分钟 55：上游公布约 60 次以上回 429；12-29 实测 10 秒 70 次没有 429，但按公布规则留余量只多花约 2 分钟。
- 默认等待 65 分钟：覆盖一次完整的滚动窗口。
- 不 bump `AIHOT_CONNECTOR_VERSION`：freeze 的布局没有变化，计划顺序变化已由 `lane_plan_hash` 约束。
