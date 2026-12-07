#!/usr/bin/env python3
"""交接手册的一键分步演练（只沿用现有核验入口，不新增核验语义）。

它在临时干净数据目录上启动真实的 cablequorum HTTP 服务，对
``handover/packages`` 下两包脱敏材料依次执行手册中的同一组步骤：

  0. 运行既有全组有界检查 ``python3 -m cablequorum.verify``（可用 --skip-baseline 跳过）；
  1. POST /api/verify 复算检修封存件（原试算三栏之第①栏），并 GET 回封存件；
  2. POST /api/captures 导入同标题后采录制（内容标识必须与 manifest 一致）；
  3. GET /api/pairs、/api/counters、/api/frame、/api/export 逐项核对
     双端互认、计数窗、哈希落点与转发 CSV 字节；
  4. 对 A 跨代补证、B 的 M2 补证、B-Δ 缺对端观测及其补证变体做同样核对；
  5. 校验 signoff-ledger.csv 收录全部标识。

任何断言失败都会以非零退出码结束，并打印缺失的最小补证提示。

用法：
    python3 handover/scripts/rehearse.py
    python3 handover/scripts/rehearse.py --data /tmp/cq-handover-drill --keep-data
    python3 handover/scripts/rehearse.py --skip-baseline
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from cablequorum.server import create_server  # noqa: E402

PACKAGES = ROOT / "handover" / "packages"
LEDGER = ROOT / "handover" / "signoff" / "signoff-ledger.csv"


class Drill:
    def __init__(self, base: str):
        self.base = base
        self.failures: list[str] = []
        self.checks = 0

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks += 1
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] {name}" + (f" — {detail}" if detail and not ok else ""))
        if not ok:
            self.failures.append(f"{name}: {detail}")

    def request(self, path: str, payload=None, expect_status: int = 200, raw: bool = False):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        req = Request(self.base + path, data, {"Content-Type": "application/json"} if data else {})
        try:
            response = urlopen(req, timeout=15)
        except HTTPError as exc:
            response = exc
        with response:
            body = response.read().decode("utf-8")
            if response.code != expect_status:
                raise AssertionError(f"{path} 期望 HTTP {expect_status}，实际 {response.code}: {body[:300]}")
            if raw or response.headers.get_content_type() != "application/json":
                return body
            return json.loads(body)

    def get_json(self, path: str):
        return self.request(path)

    def get_text(self, path: str) -> str:
        return self.request(path, raw=True)


@contextmanager
def loopback(data_dir: Path):
    server: ThreadingHTTPServer = create_server(0, str(data_dir), False)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def run_baseline() -> bool:
    print("步骤 0：沿用现有核验入口 python3 -m cablequorum.verify（11 组）")
    proc = subprocess.run([sys.executable, "-m", "cablequorum.verify"], cwd=ROOT,
                          text=True, capture_output=True)
    print(proc.stdout.strip())
    if proc.returncode != 0:
        print(proc.stderr)
        return False
    return True


def verify_receipt(drill: Drill, pkg_dir: Path, manifest: dict) -> None:
    sealed = manifest["sealed"]
    receipt_path = pkg_dir / sealed["file"]
    receipt_doc = json.loads(receipt_path.read_text(encoding="utf-8"))
    print(f"  封存件 {receipt_path.relative_to(ROOT)}")
    result = drill.request("/api/verify", receipt_doc)
    drill.check("① /api/verify 复算返回同一封存标识",
                result.get("id") == sealed["receipt_id"],
                f"返回 {result.get('id')}，台账 {sealed['receipt_id']}")
    drill.check("① /api/verify 回写的录制标识一致",
                result.get("capture_id") == sealed["capture_id"],
                f"返回 {result.get('capture_id')}，台账 {sealed['capture_id']}")
    fetched = drill.get_json(f"/api/receipts/{sealed['receipt_id']}")
    drill.check("① GET /api/receipts/<id> 取回与封存文件逐结构一致", fetched == receipt_doc)
    stored_capture = drill.get_json(f"/api/captures/{sealed['capture_id']}")
    drill.check("① 封存内嵌录制可按 capture_id 重开",
                stored_capture["title"] == manifest["title"]
                and stored_capture["systems"] == manifest["systems"])


def check_scenario(drill: Drill, pkg_dir: Path, scenario: dict) -> str | None:
    """导入一个后采场景并把四类视图与 manifest 逐项核对；返回导入标识。"""
    rel = scenario["capture_file"]
    capture_path = ROOT / "handover" / rel
    raw_doc = json.loads(capture_path.read_text(encoding="utf-8"))
    imported = drill.request("/api/captures", raw_doc)
    cid = imported["id"]
    drill.check(f"[{scenario['id']}] 导入后采录制标识与规范摘要一致",
                cid == scenario["capture_id"], f"live={cid} manifest={scenario['capture_id']}")

    tick = scenario["decision_tick"]
    pairs = {r["port"]: r["status"] for r in drill.get_json(f"/api/pairs?id={cid}&tick={tick}")}
    frame = drill.get_json(f"/api/frame?id={cid}&tick={tick}")
    counters_end = {
        (r["side"], r["port"]): r
        for r in drill.get_json(f"/api/counters?id={cid}&tick={scenario['window'][1]}")
    }

    agg = scenario["aggregate_at_decision"]
    drill.check(f"[{scenario['id']}] t={tick} 获选组状态 {agg['status']}",
                frame["aggregate"]["status"] == agg["status"],
                f"live={frame['aggregate']['status']}")
    sel_id = frame["aggregate"]["selected"]["id"] if frame["aggregate"]["selected"] else None
    drill.check(f"[{scenario['id']}] 获选组标识 {agg['selected_id']}", sel_id == agg["selected_id"],
                f"live={sel_id}")
    drill.check(f"[{scenario['id']}] 获选成员数 {agg['selected_members']}",
                len(frame["aggregate"]["selected"]["members"]) == agg["selected_members"],
                f"live={len(frame['aggregate']['selected']['members']) if frame['aggregate']['selected'] else 0}")

    agree = scenario["agree_flow"]
    live_flow = next(f for f in frame["flows"] if f["id"] == agree["id"])
    drill.check(f"[{scenario['id']}] 约定流 {agree['id']} 落点",
                (live_flow["status"], live_flow["port"], live_flow["bucket"])
                == (agree["status"], agree["port"], agree["bucket"]),
                f"live={(live_flow['status'], live_flow['port'], live_flow['bucket'])} "
                f"expect={(agree['status'], agree['port'], agree['bucket'])}")

    for mem in scenario["members"]:
        for port, expected_status in mem["pair_status_at_decision"].items():
            drill.check(f"[{scenario['id']}] 配对状态 {port}={expected_status}",
                        pairs.get(port) == expected_status, f"live={pairs.get(port)}")
        w = counters_end[("west", mem["west_port"])]
        e = counters_end[("east", mem["east_port"])]
        for label, live_row, expect in (
            (f"{mem['west_port']} 西端计数窗末测量", w, mem["west_counter_at_end"]),
            (f"{mem['east_port']} 东端计数窗末测量", e, mem["east_counter_at_end"]),
        ):
            for key in ("status", "window", "epoch", "tx_bytes", "rx_bytes", "tx_mbps", "rx_mbps"):
                drill.check(f"[{scenario['id']}] {label}.{key}={expect[key]}",
                            live_row.get(key) == expect[key],
                            f"live={live_row.get(key)} expect={expect[key]}")

    if scenario["csv"]["file"]:
        csv_path = ROOT / "handover" / scenario["csv"]["file"]
        shipped = csv_path.read_text(encoding="utf-8")
        live_csv = drill.get_text(f"/api/export?id={cid}")
        drill.check(f"[{scenario['id']}] 转发 CSV 与 /api/export 逐字节一致",
                    live_csv == shipped,
                    f"shipped_sha={scenario['csv']['sha256'][:12]} live_len={len(live_csv)}")
    return cid


def headline_verdicts(drill: Drill, ma: dict, mb: dict) -> None:
    """把题目要求的四条裁决用一句话再断言一次，供接班人对照签署级别。"""
    a = {s["id"]: s for s in ma["scenarios"]}
    b = {s["id"]: s for s in mb["scenarios"]}

    a1 = a["A-primary-crossgen"]
    n1 = a1["members"][0]
    drill.check("包A 栏②：w10/e10 双端互认 ready",
                n1["pair_status_at_decision"] == {"w10": "ready", "e10": "ready"})
    drill.check("包A 栏③：w10 同代窗 TX=240.0 Mbps",
                n1["west_counter_at_end"]["status"] == "measured"
                and n1["west_counter_at_end"]["tx_mbps"] == 240.0)
    drill.check("包A 栏③缺陷：e10 跨采集代 → reset 无速率",
                n1["east_counter_at_end"]["status"] == "reset"
                and n1["east_counter_at_end"]["tx_mbps"] is None)
    asup = a["A-supplement-samegen"]["members"][0]
    drill.check("包A 补证：e10 同代窗 RX=240.0 → 可签 L3",
                asup["east_counter_at_end"]["status"] == "measured"
                and asup["east_counter_at_end"]["rx_mbps"] == 240.0)

    bm = b["B-main"]
    m1 = bm["members"][0]
    m2 = bm["members"][1]
    drill.check("包B 栏③(M1)：w20/e20 ready 且 w20 TX=e20 RX=260.0",
                m1["pair_status_at_decision"] == {"w20": "ready", "e20": "ready"}
                and m1["west_counter_at_end"]["tx_mbps"] == 260.0
                and m1["east_counter_at_end"]["rx_mbps"] == 260.0
                and bm["agree_flow"]["port"] == "w20")
    drill.check("包B 栏②(M2)：w21=peer_unknown 且 e21=unseen",
                m2["pair_status_at_decision"] == {"w21": "peer_unknown", "e21": "unseen"})
    bm2 = b["B-supplement-m2"]
    m2s = next(m for m in bm2["members"] if m["role"] == "planned-member-M2-recognized")
    drill.check("包B M2 补证：e21 观测补齐后 w21/e21 ready、组 3 成员",
                m2s["pair_status_at_decision"] == {"w21": "ready", "e21": "ready"}
                and bm2["aggregate_at_decision"]["selected_members"] == 3)

    np = b["B-variant-no-peer"]
    np1 = np["members"][0]
    drill.check("B-Δ：缺对端观测时 w20=peer_unknown/e20=unseen",
                np1["pair_status_at_decision"] == {"w20": "peer_unknown", "e20": "unseen"})
    drill.check("B-Δ L1：发送口 w20 增量仍可测 TX=260.0",
                np1["west_counter_at_end"]["status"] == "measured"
                and np1["west_counter_at_end"]["tx_mbps"] == 260.0)
    drill.check("B-Δ：组 below_min(1<2)，约定流 blocked 无落点",
                np["aggregate_at_decision"]["status"] == "below_min"
                and np["aggregate_at_decision"]["selected_members"] == 1
                and np["agree_flow"]["status"] == "blocked"
                and np["agree_flow"]["port"] is None)
    restored = b["B-variant-peer-restored"]
    drill.check("B-Δ 补证：e20 观测补回后与 B-main 同一录制标识并恢复 w20 落点 L3",
                restored["capture_id"] == bm["capture_id"]
                and restored["agree_flow"]["port"] == "w20"
                and restored["aggregate_at_decision"]["status"] == "up")


def check_ledger(ma: dict, mb: dict) -> None:
    text = LEDGER.read_text(encoding="utf-8")
    ids = [ma["sealed"]["receipt_id"], ma["sealed"]["capture_id"],
           mb["sealed"]["receipt_id"], mb["sealed"]["capture_id"]]
    for m in (ma, mb):
        for s in m["scenarios"]:
            ids.append(s["capture_id"])
    missing = [i for i in ids if i not in text]
    print(f"  台账 {LEDGER.relative_to(ROOT)} 收录 {len(ids)} 个标识引用")
    if missing:
        print(f"  [FAIL] 台账缺少标识: {missing}")
        return False
    print("  [PASS] 台账收录全部封存/后采/补证录制标识")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", help="工作台数据目录（默认临时目录，演练后删除）")
    parser.add_argument("--keep-data", action="store_true", help="保留 --data 目录")
    parser.add_argument("--skip-baseline", action="store_true", help="不运行 cablequorum.verify 全组检查")
    args = parser.parse_args()

    if not args.skip_baseline and not run_baseline():
        print("既有核验入口未全绿，停止演练。")
        return 2

    if args.data:
        data_dir = Path(args.data)
        data_dir.mkdir(parents=True, exist_ok=True)
        cm = loopback(data_dir)
        cleanup = False
    else:
        tmp = tempfile.TemporaryDirectory(prefix="cq-handover-")
        data_dir = Path(tmp.name)
        cm = loopback(data_dir)
        cleanup = True

    all_ok = True
    with cm as base:
        drill = Drill(base)
        print(f"步骤 1-5：对干净工作台 {base} 演练两包材料")
        for pkg, manifest_name in (("pkg-a-crossgen", "manifest.json"),
                                   ("pkg-b-dual-member", "manifest.json")):
            pkg_dir = PACKAGES / pkg
            manifest = json.loads((pkg_dir / manifest_name).read_text(encoding="utf-8"))
            print(f"\n=== {manifest['handover_label']} ===")
            verify_receipt(drill, pkg_dir, manifest)
            for scenario in manifest["scenarios"]:
                print(f"  -- 场景 {scenario['id']}")
                check_scenario(drill, pkg_dir, scenario)
        print("\n=== 题目规定的四条裁决（签署级别） ===")
        ma = json.loads((PACKAGES / "pkg-a-crossgen" / "manifest.json").read_text(encoding="utf-8"))
        mb = json.loads((PACKAGES / "pkg-b-dual-member" / "manifest.json").read_text(encoding="utf-8"))
        headline_verdicts(drill, ma, mb)
        all_ok = check_ledger(ma, mb) and not drill.failures

    if cleanup and not args.keep_data:
        tmp.cleanup()

    print("\n" + "=" * 72)
    if drill.failures or not all_ok:
        print(f"演练未通过：{len(drill.failures)} 项断言失败，共执行 {drill.checks} 项视图核对。")
        for item in drill.failures:
            print("  - " + item)
        print("\n最小补证指引见 HANDOVER.md 与 handover/signoff/signoff-record.md。")
        return 1
    print(f"演练全部通过：{drill.checks} 项 API/证据断言 + 台账标识核对。")
    print("裁决口径：包A 栏②可结配置工单、栏③停在 L2 待 e10 同代补证；")
    print("          包B 栏③(M1 约定方向) L3 可交回承载验收，栏②(M2) 缺 e21 互认不可结整单；")
    print("          B-Δ 缺对端观测时 w20 增量仅可签 L1，补 e20 观测后恢复 L3。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
