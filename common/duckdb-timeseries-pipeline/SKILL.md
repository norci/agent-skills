---
name: duckdb-timeseries-pipeline
description: 搭 DuckDB 时间序列流水线时：一份 SQL 同时驱动全量与流式。
---

分组统计、窗口、线性拟合写进 SQL；分簇、迭代拟合写 Python UDF。

## 保行

逐行对应的统计用窗口函数 `OVER (PARTITION BY ...)`。`GROUP BY` 只在每组输出一行时用。

窗口之后按行过滤，把窗口查询包成子查询、CTE，或改用 `QUALIFY`：

```sql
SELECT * FROM (SELECT rid, avg(v) OVER (PARTITION BY grp) m FROM events) w
WHERE rid >= 10000;
```

## UDF

注册时 `type="arrow"`。UDF 内只 `predict`，模型在 UDF 外 `fit`，由闭包捕获。

```python
def cluster_fn(v1, v2):  # 收 pa.Array，返回 pa.Array
    X = np.column_stack([v1.to_numpy(), v2.to_numpy()])
    return pa.array(model.predict(X).astype("int32"))

con.create_function("cluster", cluster_fn, ["DOUBLE", "DOUBLE"], "INTEGER", type="arrow")
```

## 流式

每批顺序固定：追加 `rid` → 只对新行 `predict` → 写入累积表 → 在累积表上算窗口 → 包裹后取 `rid >= 本批首行`。

`grp_mean` 这类全组聚合在早期批次只覆盖已入库的行，与全量均值不同。自测比对末批与全量，不比对早期批次。

## 其他算子

| 需求 | 写法 |
|---|---|
| 线性拟合 | `regr_slope(y, x)`、`regr_intercept(y, x)`、`regr_r2(y, x)` |
| 多序列按时间对齐 | `ASOF JOIN ... ON a.ts >= b.ts`，取最近一行 |

## 资源

`scripts/pipeline_template.py` 是全量与流式模板，直接 `python scripts/pipeline_template.py` 运行并自校验末批。`references/benchmarks.md` 存各方法的耗时实测。
