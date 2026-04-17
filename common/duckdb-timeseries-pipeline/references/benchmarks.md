# 实测读数

环境：duckdb 2.0.1、pyarrow 26.0.1、pandas 3.1.2、numpy 2.5.5、scikit-learn 1.9.1。同一会话内连续取数，未多次取最小值。

## Arrow UDF 与逐行 UDF

同一 KMeans 模型注册成两个 UDF：`type="arrow"` 收 `pa.Array` 批量 `predict`；默认逐行模式每次 `predict` 一行。同一份 5 万行两列数据，同一 SQL。

arrow 0.0136s，逐行 5.6772s，比值 417。逐行模式每次调用只覆盖一行，arrow 每次调用覆盖一个 morsel。

## 窗口之后过滤

窗口 `avg(v) OVER (PARTITION BY grp)`，取 `rid >= 10000` 的子集，与全量窗口结果按 rid 比对。5 万行、50 组，`rid` 与 `grp` 独立。

| 写法 | 与全量窗口的最大差 | 耗时 |
|---|---|---|
| 窗口列与 `WHERE` 同层 | 0.0391 | 0.0086s |
| 子查询包裹后 `WHERE` | 7.6e-17 | 0.0076s |
| `QUALIFY` | 1.1e-16 | 0.0064s |

同层写法的差比浮点噪声大 14 个数量级，组均值按过滤后的子集算出。`QUALIFY` 的执行计划为 `Projection → Filter → Projection → Window → Scan`，过滤在窗口之上。三种写法耗时无可测差。

## 流式窗口与全量

4000 行分 4 批，`run_batch` 输出的 `grp_mean` 与全量结果按 rid 比对。

第 1 批最大差 0.2139，第 4 批最大差 0.0。末批已含全量行，早期批次只含已入库行。

## 其他算子

`regr_slope(y, x)` 与 `ASOF JOIN` 在 5 万行上均为毫秒级，未单独计时。
