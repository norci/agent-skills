"""DuckDB 时间序列流水线模板（经实测）。

用法：替换 load_data() / build_model() 为实际数据与模型，调用 run_full 或 run_batch。
依赖：pip install duckdb pandas pyarrow scikit-learn scipy
"""

import duckdb
import numpy as np
import pyarrow as pa
import pandas as pd
from sklearn.cluster import KMeans

# ---------- 1. 模型：外部 fit 一次，UDF 只 predict ----------
def build_model():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(1000, 2))
    return KMeans(8, n_init="auto").fit(X)

model = build_model()

con = duckdb.connect("pipeline.db")


def cluster_fn(v1, v2):
    """Arrow UDF：收 pa.Array，返回 pa.Array。切勿在此 fit。"""
    X = np.column_stack([v1.to_numpy(), v2.to_numpy()])
    return pa.array(model.predict(X).astype("int32"))


con.create_function(
    "cluster", cluster_fn, ["DOUBLE", "DOUBLE"], "INTEGER", type="arrow"
)

# ---------- 2. 变换 SQL：流批共用 ----------
WINDOW_SQL = """
  SELECT rid, grp, ts, v, v1, v2, cluster,
    AVG(v) OVER (PARTITION BY grp) AS grp_mean,
    AVG(v) OVER (PARTITION BY grp ORDER BY ts
                 ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS roll5
  FROM {src}
"""


# ---------- 3a. 全量 ----------
def run_full(df):
    con.register("src_full", df)
    return con.sql("""
        SELECT rid, grp, ts, v, v1, v2,
          AVG(v) OVER (PARTITION BY grp) AS grp_mean,
          AVG(v) OVER (PARTITION BY grp ORDER BY ts
                       ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS roll5,
          cluster(v1, v2) AS cluster
        FROM src_full
    """).df()


# ---------- 3b. 流式微批 ----------
con.execute("""
CREATE TABLE IF NOT EXISTS events (
  rid BIGINT, grp VARCHAR, ts TIMESTAMP, v DOUBLE, v1 DOUBLE, v2 DOUBLE, cluster INTEGER
)""")
rid = 0


def run_batch(new_df):
    global rid
    b = new_df.copy()
    if "rid" in b.columns:
        b = b.drop(columns=["rid"])
    b.insert(0, "rid", range(rid, rid + len(b)))
    first = rid
    rid += len(b)
    b["cluster"] = model.predict(b[["v1", "v2"]].values).astype("int32")  # 只对新行 predict
    con.register("nb", b[["rid", "grp", "ts", "v", "v1", "v2", "cluster"]])
    con.execute("INSERT INTO events SELECT * FROM nb")
    # 子查询包裹，防止 WHERE 下推破坏窗口语义
    return con.sql(
        f"SELECT * FROM ({WINDOW_SQL.format(src='events')}) w WHERE rid >= {first}"
    ).df()


# ---------- 自测 ----------
if __name__ == "__main__":
    con.execute("DELETE FROM events")   # 清空历史，保证自测可重复
    rid = 0
    rng = np.random.default_rng(0)
    N = 10000
    df = pd.DataFrame({
        "rid": np.arange(N),
        "grp": rng.integers(0, 20, N).astype(str),
        "ts": pd.date_range("2024-01-01", periods=N, freq="s"),
        "v": rng.normal(size=N),
        "v1": rng.normal(size=N),
        "v2": rng.normal(size=N),
    })
    full = run_full(df)
    print(f"全量: {len(full)} 行, 列={list(full.columns)}")

    streamed = []
    for i in range(0, N, 1000):
        streamed.append(run_batch(df.iloc[i:i+1000].reset_index(drop=True)))
    out = pd.concat(streamed)
    print(f"流式: {len(out)} 行")

    # 校验末批（数据全部入库后）窗口值 == 全量窗口值
    # 注意：早期批次的 grp_mean 只基于当时已入库的数据，与最终全量不同，这是流式语义，非 bug
    full_idx = full.set_index("rid")
    last = out.iloc[-1000:].set_index("rid")
    ok = np.allclose(last["grp_mean"], full_idx.loc[last.index, "grp_mean"])
    ok2 = np.allclose(last["roll5"], full_idx.loc[last.index, "roll5"])
    print(f"末批窗口与全量一致: grp_mean={ok}, roll5={ok2}")
    assert ok and ok2, "末批窗口结果与全量不一致，检查 WHERE 是否被下推"
