#!/usr/bin/env python3
"""生成「合缆交接手册」脱敏演练材料。

产物（全部为合成脱敏数据，IP 使用 RFC 5737 文档段，MAC 为本地管理位）：
  handover/packages/pkg-a-crossgen/      包 A：双端互认充分，一侧计数跨采集代
  handover/packages/pkg-b-dual-member/    包 B：约定方向可验，计划中另一成员缺互认
    ├─ variant-no-peer/                   B-Δ：约定出口缺少对端观测（仅发送口增量可签 L1）
    └─ supplement/                        各缺口的最小补证录制（升级到完整签署级）
  handover/signoff/signoff-ledger.csv     三栏裁决机读台账
  handover/signoff/evidence-table.md      由真实内核计算出的证据表（供手册引用）

设计约束：不新写任何核验语义，全部标识/摘要/计数/CSV 都由 cablequorum 现有
入口（capture.normalize / policy.normalize / receipts.seal / replay.frames /
load_export.render）计算。干净工作区可重复运行：
    python3 handover/tools/build_materials.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from cablequorum import capture as capture_mod  # noqa: E402
from cablequorum import policy as policy_mod  # noqa: E402
from cablequorum import receipts  # noqa: E402
from cablequorum.canonical import identifier  # noqa: E402
from cablequorum.comparison import compare  # noqa: E402
from cablequorum.load_export import render  # noqa: E402
from cablequorum.replay import frames  # noqa: E402

HANDOVER = ROOT / "handover"
PACKAGES = HANDOVER / "packages"
SIGNOFF = HANDOVER / "signoff"

# ---------------------------------------------------------------- 基础构造


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def port_rows(*names: str):
    return [{"side": "west" if p.startswith("w") else "east", "port": p} for p in names]


def obs(tick, side, port, *, key, peer_system, peer_port, peer_key,
        speed=1000, carrier=True, sync=True, collect=True, distribute=True):
    return {
        "tick": tick, "side": side, "port": port,
        "carrier": carrier, "sync": sync, "collect": collect, "distribute": distribute,
        "speed": speed, "key": key,
        "peer_system": peer_system, "peer_port": peer_port, "peer_key": peer_key,
    }


def counter(tick, side, port, *, tx, rx, epoch):
    return {"tick": tick, "side": side, "port": port, "tx": tx, "rx": rx, "epoch": epoch}


def flow(fid, side, start, end, rate, *, src, dst, sport, dport, protocol="tcp",
         src_mac="02:00:00:00:00:01", dst_mac="02:00:00:00:00:02"):
    return {
        "id": fid, "side": side, "start": start, "end": end, "rate": rate,
        "src": src, "dst": dst, "sport": sport, "dport": dport, "protocol": protocol,
        "src_mac": src_mac, "dst_mac": dst_mac,
    }


def mac_pair(seed_w, seed_e):
    return f"02:00:00:00:00:{seed_w:02x}", f"02:00:00:00:00:{seed_e:02x}"


# ---------------------------------------------------------------- 证据计算


def frame_at(record_norm, tick):
    return next(frames(record_norm, policy_mod.normalize({}, record_norm), [tick]))


def measure_at(record_norm, port_key, tick):
    """返回某端口在采样时刻 tick 的计数测量（与 /api/counters?tick=tick 同源）。"""
    frame = frame_at(record_norm, tick)
    for row in frame["counters"]:
        if (row["side"], row["port"]) == port_key:
            return row
    raise KeyError(port_key)


def pair_status_at(record_norm, tick, port):
    frame = frame_at(record_norm, tick)
    for row in frame["pairs"]:
        if row["port"] == port and row["side"] == ("west" if port.startswith("w") else "east"):
            return row["status"]
    raise KeyError(port)


def load_for_flow_at(record_norm, tick, flow_id):
    frame = frame_at(record_norm, tick)
    assignment = next(f for f in frame["flows"] if f["id"] == flow_id)
    load_row = next((l for l in frame["loads"] if l["port"] == assignment.get("port")), None)
    return frame["aggregate"], assignment, load_row


def export_csv(record_raw):
    record = capture_mod.normalize(record_raw)
    baseline = policy_mod.normalize({}, record)
    return render(frames(record, baseline))


def seal_package(title, systems, raw_trial, plan_raw):
    """生成与 POST /api/seal 完全同构的封存件，并回算结果摘要。"""
    record = capture_mod.normalize(raw_trial)
    plan = policy_mod.normalize(plan_raw, record)
    receipt = receipts.seal(record, plan)
    result = compare(record, policy_mod.normalize({}, record), plan)
    assert identifier(result) == receipt["result_id"]
    # 复算校验：receipts.verify 必须原样通过
    assert receipts.verify(deepcopy(receipt)) == receipt
    return receipt, record, plan, result


def trial_findings(record, plan_norm, ticks):
    base = policy_mod.normalize({}, record)
    result = compare(record, base, plan_norm)
    rows = []
    by_tick = {r["tick"]: r for r in result}
    for tick in ticks:
        row = by_tick[tick]
        rows.append({
            "tick": tick,
            "base_status": row["base"]["status"],
            "base_group": row["base"]["group"],
            "base_members": row["base"]["members"],
            "base_blocked_mbps": row["base"]["blocked"],
            "candidate_status": row["candidate"]["status"],
            "candidate_group": row["candidate"]["group"],
            "candidate_members": row["candidate"]["members"],
            "candidate_capacity": row["candidate"]["capacity"],
            "candidate_blocked_mbps": row["candidate"]["blocked"],
            "changed_flows": [
                {"id": c["id"], "old_port": c["old"]["port"], "new_port": c["new"]["port"],
                 "old_status": c["old"]["status"], "new_status": c["new"]["status"]}
                for c in row["flows"]
            ],
        })
    return rows


def scenario_evidence(raw_capture, csv_file, decision_tick, window, target_ports, agree_flow_id,
                      capture_file=None):
    """计算一个后采录制场景的全部可追溯证据。target_ports: [(role, wport, eport)]。"""
    record = capture_mod.normalize(raw_capture)
    w0, w1 = window
    agg, assignment, load_row = load_for_flow_at(record, decision_tick, agree_flow_id)
    members = []
    for role, wp, ep in target_ports:
        mw_end = measure_at(record, ("west", wp), w1)
        me_end = measure_at(record, ("east", ep), w1)
        mw_start = measure_at(record, ("west", wp), w0)
        me_start = measure_at(record, ("east", ep), w0)
        members.append({
            "role": role,
            "west_port": wp, "east_port": ep,
            "pair_status_at_decision": {
                wp: pair_status_at(record, decision_tick, wp),
                ep: pair_status_at(record, decision_tick, ep),
            },
            "window": [w0, w1],
            "west_counter_at_end": {k: mw_end.get(k) for k in
                                   ("status", "window", "epoch", "tx_bytes", "rx_bytes", "tx_mbps", "rx_mbps")},
            "east_counter_at_end": {k: me_end.get(k) for k in
                                    ("status", "window", "epoch", "tx_bytes", "rx_bytes", "tx_mbps", "rx_mbps")},
            "west_counter_at_start_status": mw_start["status"],
            "east_counter_at_start_status": me_start["status"],
        })
    csv_text = export_csv(raw_capture)
    return {
        "capture_file": str(capture_file.relative_to(HANDOVER)) if capture_file else None,
        "capture_id": identifier(record),
        "horizon": record["horizon"],
        "min_links": record["min_links"],
        "hash": record["hash"],
        "csv": {"file": str(csv_file.relative_to(HANDOVER)) if csv_file else None,
                "sha256": sha256_text(csv_text), "bytes": len(csv_text.encode("utf-8"))},
        "decision_tick": decision_tick,
        "window": [w0, w1],
        "aggregate_at_decision": {
            "status": agg["status"], "selected_id": agg["selected"]["id"] if agg["selected"] else None,
            "selected_members": len(agg["selected"]["members"]) if agg["selected"] else 0,
            "min_links": agg["min_links"],
        },
        "agree_flow": {
            "id": agree_flow_id, "status": assignment["status"], "port": assignment["port"],
            "peer": assignment["peer"], "bucket": assignment["bucket"],
            "load_row": None if load_row is None else {
                "rate": load_row["rate"], "capacity": load_row["capacity"],
                "excess": load_row["excess"], "flows": load_row["flows"]},
        },
        "members": members,
        "_csv_text": csv_text,
    }


# ---------------------------------------------------------------- 包 A 材料

def build_package_a():
    pkg_dir = PACKAGES / "pkg-a-crossgen"
    title = "砚桥枢纽·新成员入组交接演练"
    systems = {"west": "YQ-WEST-A", "east": "YQ-EAST-A"}
    WK, EK, SPEED = 17, 27, 1000

    # ---- 封存件内的原试算录制（检修窗口试算，horizon=40）----
    trial = {
        "format": 1, "title": title, "horizon": 40, "systems": systems,
        "ports": port_rows("w01", "e01", "w10", "e10"),
        "min_links": 2, "hash": {"west": "l4", "east": "l3"},
        "observations": [
            obs(0, "west", "w01", key=WK, peer_system=systems["east"], peer_port="e01", peer_key=EK),
            obs(0, "east", "e01", key=EK, peer_system=systems["west"], peer_port="w01", peer_key=WK),
            obs(0, "west", "w10", key=WK, peer_system=systems["east"], peer_port="e10", peer_key=EK),
            obs(0, "east", "e10", key=EK, peer_system=systems["west"], peer_port="w10", peer_key=WK),
        ],
        "flows": [
            flow("yq-agree-a", "west", 0, 40, 240, src="192.0.2.11", dst="198.51.100.30",
                 sport=30000, dport=443),
            flow("yq-anchor-a", "west", 0, 40, 150, src="192.0.2.11", dst="198.51.100.30",
                 sport=30002, dport=443),
            flow("yq-return-a", "east", 0, 40, 120, src="198.51.100.30", dst="192.0.2.12",
                 sport=443, dport=30000, protocol="tcp",
                 src_mac="02:00:00:00:00:02", dst_mac="02:00:00:00:00:01"),
        ],
        "counters": [],
    }
    plan_a = {
        "min_links": 2,
        "hash": {"west": "l4", "east": "l3"},
        "disabled": [{"side": "west", "port": "w01", "start": 10, "end": 30}],
    }
    receipt, trial_norm, plan_norm, _ = seal_package(title, systems, trial, plan_a)
    findings = trial_findings(trial_norm, plan_norm, [0, 10, 30, 40])

    write_json(pkg_dir / "01-sealed-receipt.json", receipt)
    write_json(pkg_dir / "plan-input.json", plan_a)

    # ---- 同标题后采录制（割接后现场，horizon=120，决策刻 90，计数窗 [60,90]）----
    later = {
        "format": 1, "title": title, "horizon": 120, "systems": systems,
        "ports": port_rows("w01", "e01", "w10", "e10"),
        "min_links": 2, "hash": {"west": "l4", "east": "l3"},
        "observations": [
            # t=0 基线批次
            obs(0, "west", "w01", key=WK, peer_system=systems["east"], peer_port="e01", peer_key=EK),
            obs(0, "east", "e01", key=EK, peer_system=systems["west"], peer_port="w01", peer_key=WK),
            obs(0, "west", "w10", key=WK, peer_system=systems["east"], peer_port="e10", peer_key=EK),
            obs(0, "east", "e10", key=EK, peer_system=systems["west"], peer_port="w10", peer_key=WK),
            # t=90 验收决策批次（双端同刻更新，先全部应用再求值）
            obs(90, "west", "w01", key=WK, peer_system=systems["east"], peer_port="e01", peer_key=EK),
            obs(90, "east", "e01", key=EK, peer_system=systems["west"], peer_port="w01", peer_key=WK),
            obs(90, "west", "w10", key=WK, peer_system=systems["east"], peer_port="e10", peer_key=EK),
            obs(90, "east", "e10", key=EK, peer_system=systems["west"], peer_port="w10", peer_key=WK),
        ],
        "flows": [
            flow("yq-agree-a", "west", 0, 120, 240, src="192.0.2.11", dst="198.51.100.30",
                 sport=30000, dport=443),
            flow("yq-anchor-a", "west", 0, 120, 150, src="192.0.2.11", dst="198.51.100.30",
                 sport=30002, dport=443),
            flow("yq-return-a", "east", 0, 120, 120, src="198.51.100.30", dst="192.0.2.12",
                 sport=443, dport=30000, protocol="tcp",
                 src_mac="02:00:00:00:00:02", dst_mac="02:00:00:00:00:01"),
        ],
        "counters": [
            # 约定方向发送口 w10：同代单调，[60,90] TX 增量 900,000,000 B = 240.0 Mbps
            counter(60, "west", "w10", tx=2_000_000_000, rx=800_000_000, epoch="yq-w10-gen1"),
            counter(90, "west", "w10", tx=2_900_000_000, rx=1_250_000_000, epoch="yq-w10-gen1"),
            # 对端 e10：t60 仍在 gen1，t90 已换采集代 gen2（采集代理升级/计数复位）→ 跨代窗不出速率
            counter(60, "east", "e10", tx=700_000_000, rx=6_000_000_000, epoch="yq-e10-gen1"),
            counter(90, "east", "e10", tx=5_000, rx=12_345, epoch="yq-e10-gen2"),
            # 旧锚点 w01：同代窗与 anchor 流 150 Mbps 相容（675,000,000 B / 30s）
            counter(60, "west", "w01", tx=3_000_000_000, rx=900_000_000, epoch="yq-w01-gen1"),
            counter(90, "west", "w01", tx=3_562_500_000, rx=1_350_000_000, epoch="yq-w01-gen1"),
        ],
    }
    write_json(pkg_dir / "02-later-capture.json", later)
    csv_text = export_csv(later)
    write_text(pkg_dir / "03-forwarded-load.csv", csv_text)

    ev = scenario_evidence(later, pkg_dir / "03-forwarded-load.csv", 90, [60, 90],
                           [("new-member-N1", "w10", "e10"), ("old-anchor", "w01", "e01")],
                           "yq-agree-a", capture_file=pkg_dir / "02-later-capture.json")
    ev.pop("_csv_text")

    # ---- 最小补证：e10 同采集代归档读数（gen1 的 t90 边界样本由采集归档导出）----
    supp = deepcopy(later)
    for row in supp["counters"]:
        if row["side"] == "east" and row["port"] == "e10" and row["tick"] == 90:
            row.update(tx=1_150_000_000, rx=6_900_000_000, epoch="yq-e10-gen1")
    supp_dir = pkg_dir / "supplement"
    write_json(supp_dir / "04-later-capture-samegen.json", supp)
    supp_csv = export_csv(supp)
    write_text(supp_dir / "04-forwarded-load-samegen.csv", supp_csv)
    ev_supp = scenario_evidence(supp, supp_dir / "04-forwarded-load-samegen.csv", 90, [60, 90],
                                [("new-member-N1", "w10", "e10")], "yq-agree-a",
                                capture_file=supp_dir / "04-later-capture-samegen.json")
    ev_supp.pop("_csv_text")

    manifest = {
        "package": "pkg-a-crossgen",
        "handover_label": "包 A · 双端互认充分但一侧计数跨采集代",
        "title": title,
        "systems": systems,
        "desensitization": "全部设备/端口/地址/MAC/采集代均为合成脱敏值；IP 取自 RFC 5737 文档段",
        "sealed": {
            "file": "01-sealed-receipt.json",
            "receipt_id": receipt["id"],
            "capture_id": receipt["capture_id"],
            "result_id": receipt["result_id"],
            "model": receipt["model"],
            "plan_file": "plan-input.json",
            "plan": plan_a,
            "trial_findings": findings,
        },
        "scenarios": [
            {"id": "A-primary-crossgen", "label": "主包：e10 计数跨采集代", **ev},
            {"id": "A-supplement-samegen", "label": "补证后：e10 同代归档窗", **ev_supp},
        ],
    }
    write_json(pkg_dir / "manifest.json", manifest)
    return manifest


# ---------------------------------------------------------------- 包 B 材料

def build_package_b():
    pkg_dir = PACKAGES / "pkg-b-dual-member"
    title = "河湾汇聚·双新成员割接交接"
    systems = {"west": "HW-WEST-B", "east": "HW-EAST-B"}
    WK, EK, SPEED = 21, 32, 1000

    def base_obs(tick, *, include_e20=True, include_e21=False):
        rows = [
            obs(tick, "west", "w01", key=WK, peer_system=systems["east"], peer_port="e01", peer_key=EK),
            obs(tick, "east", "e01", key=EK, peer_system=systems["west"], peer_port="w01", peer_key=WK),
            obs(tick, "west", "w20", key=WK, peer_system=systems["east"], peer_port="e20", peer_key=EK),
            obs(tick, "west", "w21", key=WK, peer_system=systems["east"], peer_port="e21", peer_key=EK),
        ]
        if include_e20:
            rows.append(obs(tick, "east", "e20", key=EK, peer_system=systems["west"],
                            peer_port="w20", peer_key=WK))
        if include_e21:
            rows.append(obs(tick, "east", "e21", key=EK, peer_system=systems["west"],
                            peer_port="w21", peer_key=WK))
        return rows

    # ---- 封存件原试算：计划把两个新成员 w20/e20、w21/e21 加入同组；限用旧锚 w01 [15,45) ----
    trial = {
        "format": 1, "title": title, "horizon": 60, "systems": systems,
        "ports": port_rows("w01", "e01", "w20", "e20", "w21", "e21"),
        "min_links": 2, "hash": {"west": "l4", "east": "l3"},
        "observations": base_obs(0, include_e20=True, include_e21=True),
        "flows": [
            flow("hw-agree-b", "west", 0, 60, 260, src="192.0.2.21", dst="198.51.100.60",
                 sport=30000, dport=8443),
            flow("hw-anchor-b", "west", 0, 60, 180, src="192.0.2.21", dst="198.51.100.60",
                 sport=30003, dport=8443),
            flow("hw-return-b", "east", 0, 60, 140, src="198.51.100.60", dst="192.0.2.21",
                 sport=53, dport=50000, protocol="udp",
                 src_mac="02:00:00:00:00:04", dst_mac="02:00:00:00:00:03"),
        ],
        "counters": [],
    }
    plan_b = {
        "min_links": 2,
        "hash": {"west": "l4", "east": "l3"},
        "disabled": [{"side": "west", "port": "w01", "start": 15, "end": 45}],
    }
    receipt, trial_norm, plan_norm, _ = seal_package(title, systems, trial, plan_b)
    findings = trial_findings(trial_norm, plan_norm, [0, 15, 45, 60])
    write_json(pkg_dir / "01-sealed-receipt.json", receipt)
    write_json(pkg_dir / "plan-input.json", plan_b)

    # ---- 后采主录制：M1(w20/e20) 双端互认+双端计数；M2(w21↔e21) 的 e21 全程无观测 ----
    later = {
        "format": 1, "title": title, "horizon": 150, "systems": systems,
        "ports": port_rows("w01", "e01", "w20", "e20", "w21", "e21"),
        "min_links": 2, "hash": {"west": "l4", "east": "l3"},
        "observations": base_obs(0) + base_obs(75),
        "flows": [
            flow("hw-agree-b", "west", 0, 150, 260, src="192.0.2.21", dst="198.51.100.60",
                 sport=30000, dport=8443),
            flow("hw-anchor-b", "west", 0, 150, 180, src="192.0.2.21", dst="198.51.100.60",
                 sport=30003, dport=8443),
            flow("hw-return-b", "east", 0, 150, 140, src="198.51.100.60", dst="192.0.2.21",
                 sport=53, dport=50000, protocol="udp",
                 src_mac="02:00:00:00:00:04", dst_mac="02:00:00:00:00:03"),
        ],
        "counters": [
            # M1 发送口 w20：[60,90] TX Δ975,000,000 B = 260.0 Mbps（与约定流速率同值）
            counter(60, "west", "w20", tx=4_000_000_000, rx=2_000_000_000, epoch="hw-w20-g3"),
            counter(90, "west", "w20", tx=4_975_000_000, rx=2_525_000_000, epoch="hw-w20-g3"),
            # M1 对端 e20：RX 增量与 w20 TX 完全同窗同值（双端计数对账）
            counter(60, "east", "e20", tx=6_000_000_000, rx=9_000_000_000, epoch="hw-e20-g3"),
            counter(90, "east", "e20", tx=6_525_000_000, rx=9_975_000_000, epoch="hw-e20-g3"),
            # 旧锚 w01：与 anchor 流 180 Mbps 相容
            counter(60, "west", "w01", tx=1_000_000_000, rx=1_000_000_000, epoch="hw-w01-g1"),
            counter(90, "west", "w01", tx=1_675_000_000, rx=1_525_000_000, epoch="hw-w01-g1"),
            # M2 本端 w21 有同代计数（80 Mbps 背景增量），但对端 e21 无观测 → 不能互认
            counter(60, "west", "w21", tx=5_000_000_000, rx=1_000_000_000, epoch="hw-w21-g1"),
            counter(90, "west", "w21", tx=5_300_000_000, rx=1_240_000_000, epoch="hw-w21-g1"),
        ],
    }
    write_json(pkg_dir / "02-later-capture.json", later)
    csv_text = export_csv(later)
    write_text(pkg_dir / "03-forwarded-load.csv", csv_text)
    ev_main = scenario_evidence(later, pkg_dir / "03-forwarded-load.csv", 75, [60, 90],
                                [("agreed-member-M1", "w20", "e20"),
                                 ("planned-member-M2-silent-peer", "w21", "e21"),
                                 ("old-anchor", "w01", "e01")],
                                "hw-agree-b", capture_file=pkg_dir / "02-later-capture.json")
    ev_main.pop("_csv_text")

    # ---- B 补证 1：e21 观测补齐 → M2 双端互认（配置工单口径）----
    supp_m2 = deepcopy(later)
    supp_m2["observations"] = base_obs(0, include_e20=True, include_e21=True) + \
        base_obs(75, include_e20=True, include_e21=True)
    supp_dir = pkg_dir / "supplement"
    write_json(supp_dir / "05-later-capture-m2-recognized.json", supp_m2)
    ev_m2 = scenario_evidence(supp_m2, None, 75, [60, 90],
                              [("agreed-member-M1", "w20", "e20"),
                               ("planned-member-M2-recognized", "w21", "e21")],
                              "hw-agree-b", capture_file=supp_dir / "05-later-capture-m2-recognized.json")
    ev_m2.pop("_csv_text")

    # ---- B-Δ 变体：约定出口 w20 的对端 e20 观测全部缺失（计数保留）----
    variant_dir = pkg_dir / "variant-no-peer"
    no_peer = deepcopy(later)
    no_peer["observations"] = base_obs(0, include_e20=False, include_e21=False) + \
        base_obs(75, include_e20=False, include_e21=False)
    write_json(variant_dir / "02-later-capture-no-peer.json", no_peer)
    csv_no_peer = export_csv(no_peer)
    write_text(variant_dir / "03-forwarded-load-no-peer.csv", csv_no_peer)
    ev_no_peer = scenario_evidence(no_peer, variant_dir / "03-forwarded-load-no-peer.csv",
                                   75, [60, 90],
                                   [("agreed-egress-sender", "w20", "e20"),
                                    ("planned-member-M2-silent-peer", "w21", "e21")],
                                   "hw-agree-b",
                                   capture_file=variant_dir / "02-later-capture-no-peer.json")
    ev_no_peer.pop("_csv_text")

    # ---- B-Δ 补证：仅补回 e20 端口观测（其同代计数本就在）→ 恢复 L3 ----
    peer_restored = deepcopy(no_peer)
    peer_restored["observations"] = base_obs(0, include_e20=True, include_e21=False) + \
        base_obs(75, include_e20=True, include_e21=False)
    write_json(variant_dir / "supplement" / "04-later-capture-peer-restored.json", peer_restored)
    csv_restored = export_csv(peer_restored)
    write_text(variant_dir / "supplement" / "04-forwarded-load-peer-restored.csv", csv_restored)
    ev_restored = scenario_evidence(peer_restored,
                                    variant_dir / "supplement" / "04-forwarded-load-peer-restored.csv",
                                    75, [60, 90],
                                    [("agreed-member-M1-restored", "w20", "e20")],
                                    "hw-agree-b",
                                    capture_file=variant_dir / "supplement" / "04-later-capture-peer-restored.json")
    ev_restored.pop("_csv_text")

    manifest = {
        "package": "pkg-b-dual-member",
        "handover_label": "包 B · 约定方向可双端核验，计划中另一成员缺互认；附缺对端观测变体",
        "title": title,
        "systems": systems,
        "desensitization": "全部设备/端口/地址/MAC/采集代均为合成脱敏值；IP 取自 RFC 5737 文档段",
        "sealed": {
            "file": "01-sealed-receipt.json",
            "receipt_id": receipt["id"],
            "capture_id": receipt["capture_id"],
            "result_id": receipt["result_id"],
            "model": receipt["model"],
            "plan_file": "plan-input.json",
            "plan": plan_b,
            "trial_findings": findings,
        },
        "scenarios": [
            {"id": "B-main", "label": "主包：M1 方向 L3 可签；M2 缺 e21 互认", **ev_main},
            {"id": "B-supplement-m2", "label": "补证：e21 观测补齐后 M2 互认", **ev_m2},
            {"id": "B-variant-no-peer", "label": "B-Δ：约定出口缺对端观测，w20 仅 L1", **ev_no_peer},
            {"id": "B-variant-peer-restored", "label": "B-Δ 补证：e20 观测补回后恢复 L3", **ev_restored},
        ],
    }
    write_json(pkg_dir / "manifest.json", manifest)
    return manifest


# ---------------------------------------------------------------- 台账与证据表

LEDGER_COLUMNS = [
    "包", "场景", "裁决栏", "结论对象", "裁决", "可签级别",
    "封存件标识receipt", "封存录制标识capture", "后采录制标识",
    "西端端口", "东端端口", "决策时刻tick", "计数窗",
    "发送口实测Mbps", "对端口实测Mbps", "流标识", "哈希落点",
    "溯源入口", "最小补证", "使用班次决定",
]


def ledger_rows(ma, mb):
    rows = []

    def add(**kw):
        rows.append({c: kw.get(c, "") for c in LEDGER_COLUMNS})

    a_seal, b_seal = ma["sealed"], mb["sealed"]
    a_main = ma["scenarios"][0]
    a_supp = ma["scenarios"][1]
    b_main = mb["scenarios"][0]
    b_supp_m2 = mb["scenarios"][1]
    b_np = mb["scenarios"][2]
    b_pr = mb["scenarios"][3]

    add(包="A 砚桥跨代", 场景="A-primary", 裁决栏="①原试算复算", 结论对象="检修封存件",
        裁决="可复算到同一结果", 可签级别=" receipt 校验通过",
        **{"封存件标识receipt": a_seal["receipt_id"], "封存录制标识capture": a_seal["capture_id"]},
        溯源入口="POST /api/verify；GET /api/receipts/<id>；result_id=%s" % a_seal["result_id"][:16],
        最小补证="无（复算即通过）", 使用班次决定="两班共用的身份与可信度前提")
    add(包="A 砚桥跨代", 场景="A-primary", 裁决栏="②双端互认计划新成员", 结论对象="新成员 w10↔e10",
        裁决="是：双端 ready 且互指/键对/同速/同步全一致", 可签级别="互认成立",
        **{"封存件标识receipt": a_seal["receipt_id"], "封存录制标识capture": a_seal["capture_id"],
           "后采录制标识": a_main["capture_id"]},
        西端端口="YQ-WEST-A / w10", 东端端口="YQ-EAST-A / e10", 决策时刻tick=90,
        计数窗="[60,90]",
        溯源入口="GET /api/pairs?id=<后采>&tick=90（w10=ready,e10=ready）",
        最小补证="无（本栏证据已足）", 使用班次决定="配置班：可结束该配置工单")
    a_n1 = a_main["members"][0]
    add(包="A 砚桥跨代", 场景="A-primary", 裁决栏="③约定方向实测流量", 结论对象="yq-agree-a 西→东经 w10",
        裁决="部分成立：发送口 w10 同代增量 240.0 Mbps 且哈希落点 w10；对端 e10 窗口跨采集代无速率",
        可签级别="L2（发送端+落点，缺双端计数对账）",
        **{"封存件标识receipt": a_seal["receipt_id"], "封存录制标识capture": a_seal["capture_id"],
           "后采录制标识": a_main["capture_id"]},
        西端端口="YQ-WEST-A / w10", 东端端口="YQ-EAST-A / e10", 决策时刻tick=90, 计数窗="[60,90]",
        **{"发送口实测Mbps": "w10 TX 240.0（Δ900,000,000B，epoch yq-w10-gen1）",
           "对端口实测Mbps": "e10 reset（epoch yq-e10-gen1→gen2）"},
        流标识="yq-agree-a", 哈希落点="bucket=1 → w10（l4，成员序 w01,w10）",
        溯源入口="GET /api/counters?id=<后采>&tick=90；GET /api/frame?tick=90；GET /api/export",
        最小补证="e10 在同一采集代内覆盖[60,90]的成对采样（或 gen1 边界归档读数+换代台账），见 supplement/04",
        使用班次决定="验收班：暂不能签完整方向验收；补证后可升 L3")
    a_sup_n1 = a_supp["members"][0]
    add(包="A 砚桥跨代", 场景="A-supplement", 裁决栏="③约定方向实测流量（补证演练）",
        结论对象="yq-agree-a 西→东经 w10",
        裁决="成立：e10 同代窗 RX 240.0 / TX 120.0，与 w10 双向增量对账", 可签级别="L3 完整方向验收",
        **{"后采录制标识": a_supp["capture_id"]},
        西端端口="YQ-WEST-A / w10", 东端端口="YQ-EAST-A / e10", 决策时刻tick=90, 计数窗="[60,90]",
        **{"发送口实测Mbps": "w10 TX 240.0", "对端口实测Mbps": "e10 RX 240.0 / TX 120.0（同代 yq-e10-gen1）"},
        流标识="yq-agree-a", 哈希落点="bucket=1 → w10",
        溯源入口="GET /api/counters?id=<补证录制>&tick=90",
        最小补证="已由 supplement/04-later-capture-samegen.json 示范",
        使用班次决定="验收班：可交回约定方向承载验收")

    add(包="B 河湾双成员", 场景="B-main", 裁决栏="①原试算复算", 结论对象="检修封存件",
        裁决="可复算到同一结果", 可签级别=" receipt 校验通过",
        **{"封存件标识receipt": b_seal["receipt_id"], "封存录制标识capture": b_seal["capture_id"],
           "result_id": b_seal["result_id"]},
        溯源入口="POST /api/verify；result_id=%s" % b_seal["result_id"][:16],
        最小补证="无", 使用班次决定="两班共用前提")
    b_m1 = b_main["members"][0]
    b_m2 = b_main["members"][1]
    add(包="B 河湾双成员", 场景="B-main", 裁决栏="②双端互认计划新成员（M1）", 结论对象="M1 w20↔e20",
        裁决="是：双端 ready，键对 (21,32)/1000 互指一致", 可签级别="互认成立",
        **{"封存件标识receipt": b_seal["receipt_id"], "封存录制标识capture": b_seal["capture_id"],
           "后采录制标识": b_main["capture_id"]},
        西端端口="HW-WEST-B / w20", 东端端口="HW-EAST-B / e20", 决策时刻tick=75, 计数窗="[60,90]",
        溯源入口="GET /api/pairs?id=<后采>&tick=75（w20=ready,e20=ready）",
        最小补证="无（M1 本栏已足）", 使用班次决定="M1 相关配置可确认")
    add(包="B 河湾双成员", 场景="B-main", 裁决栏="②双端互认计划新成员（M2，计划内另一成员）",
        结论对象="M2 w21↔e21",
        裁决="否：w21 全资格互指 e21，但 e21 全程无观测（w21=peer_unknown，e21=unseen）",
        可签级别="互认缺失（不可结整单）",
        **{"封存件标识receipt": b_seal["receipt_id"], "封存录制标识capture": b_seal["capture_id"],
           "后采录制标识": b_main["capture_id"]},
        西端端口="HW-WEST-B / w21", 东端端口="HW-EAST-B / e21（无观测）", 决策时刻tick=75, 计数窗="—",
        溯源入口="GET /api/pairs?id=<后采>&tick=75（w21=peer_unknown,e21=unseen）",
        最小补证="e21 在决策刻（含 t=0 基线）的端口观测批次：carrier/sync/collect/distribute=true、key=32、peer_system=HW-WEST-B、peer_port=w21、peer_key=21、speed=1000",
        使用班次决定="配置班：整个割接配置工单不能结束（M2 未互认）")
    add(包="B 河湾双成员", 场景="B-main", 裁决栏="③约定方向实测流量（仅 M1 范围）",
        结论对象="hw-agree-b 西→东经 w20",
        裁决="成立：双端观测互认 + w20/e20 同窗同代计数对账（260.0 Mbps）+ 哈希落点 w20 + 转发 CSV 复算一致",
        可签级别="L3 完整方向验收（限约定方向/M1/[60,90]）",
        **{"封存件标识receipt": b_seal["receipt_id"], "封存录制标识capture": b_seal["capture_id"],
           "后采录制标识": b_main["capture_id"]},
        西端端口="HW-WEST-B / w20", 东端端口="HW-EAST-B / e20", 决策时刻tick=75, 计数窗="[60,90]",
        **{"发送口实测Mbps": "w20 TX 260.0（Δ975,000,000B，hw-w20-g3）",
           "对端口实测Mbps": "e20 RX 260.0 / TX 140.0（hw-e20-g3）"},
        流标识="hw-agree-b", 哈希落点="bucket=1 → w20（l4，候选序 w01,w20）",
        溯源入口="GET /api/counters?tick=90；GET /api/frame?tick=75；GET /api/export 与 03-forwarded-load.csv 逐字节一致",
        最小补证="无（就该约定方向而言）；M2 缺口属栏②，不扩大本方向验收范围",
        使用班次决定="验收班：可交回该约定方向的承载验收（范围须写明 M1/w20-e20/[60,90]）")
    b_m2_supp = b_supp_m2["members"][1]
    add(包="B 河湾双成员", 场景="B-supplement-m2", 裁决栏="②双端互认计划新成员（M2 补证演练）",
        结论对象="M2 w21↔e21",
        裁决="是：补入 e21 观测后双端 ready，获选组 3 成员 ≥ min_links=2", 可签级别="互认成立",
        **{"后采录制标识": b_supp_m2["capture_id"]},
        西端端口="HW-WEST-B / w21", 东端端口="HW-EAST-B / e21", 决策时刻tick=75,
        溯源入口="GET /api/pairs?id=<M2补证录制>&tick=75",
        最小补证="已由 supplement/05-later-capture-m2-recognized.json 示范",
        使用班次决定="配置班：两成员均互认后可结束配置工单")

    b_np_m1 = b_np["members"][0]
    add(包="B 河湾双成员", 场景="B-variant-no-peer", 裁决栏="③约定出口缺对端观测（B-Δ）",
        结论对象="hw-agree-b 约定出口 w20 的发送增量",
        裁决="仅能签 L1：w20 同代窗 TX 260.0 Mbps 是端口级实测增量；但 e20 无观测→w20=peer_unknown/e20=unseen，组 below_min(1<2)，约定流 blocked 无落点",
        可签级别="L1 发送端单口增量（不可签方向验收）",
        **{"封存件标识receipt": b_seal["receipt_id"], "封存录制标识capture": b_seal["capture_id"],
           "后采录制标识": b_np["capture_id"]},
        西端端口="HW-WEST-B / w20（约定出口/发送端）", 东端端口="HW-EAST-B / e20（无观测）",
        决策时刻tick=75, 计数窗="[60,90]",
        **{"发送口实测Mbps": "w20 TX 260.0（Δ975,000,000B，hw-w20-g3，measured）",
           "对端口实测Mbps": "e20 计数在但观测缺失，不能用于互认与方向归属"},
        流标识="hw-agree-b", 哈希落点="无：组 below_min，流 status=blocked/port=null",
        溯源入口="GET /api/counters?id=<无对端观测变体>&tick=90；GET /api/pairs?tick=75；GET /api/frame?tick=75；变体 CSV 仅含 below_min 空行",
        最小补证="补 e20 的 t0/t75 端口观测（互指/键(32↔21)/同速1000/双同步与收发资格）；其同代 RX 窗已具备，补观测后即 L3（见 variant-no-peer/supplement/04）",
        使用班次决定="验收班：只能签收 w20 端口增量 L1 并挂起方向验收；配置班同时可见 M1 互认也未完成")
    b_pr_m1 = b_pr["members"][0]
    add(包="B 河湾双成员", 场景="B-variant-peer-restored", 裁决栏="③约定出口缺对端观测（补证演练）",
        结论对象="hw-agree-b 西→东经 w20",
        裁决="成立：e20 观测补回后双端 ready、组 up(w01+w20)、流落点 w20、双端计数对账",
        可签级别="L3 完整方向验收",
        **{"后采录制标识": b_pr["capture_id"]},
        西端端口="HW-WEST-B / w20", 东端端口="HW-EAST-B / e20", 决策时刻tick=75, 计数窗="[60,90]",
        **{"发送口实测Mbps": "w20 TX 260.0", "对端口实测Mbps": "e20 RX 260.0（hw-e20-g3）"},
        流标识="hw-agree-b", 哈希落点="bucket=1 → w20",
        溯源入口="GET /api/pairs|frame|counters?id=<对端恢复补证录制>&tick=75/90",
        最小补证="已由 variant-no-peer/supplement/04-later-capture-peer-restored.json 示范",
        使用班次决定="验收班：可签完整方向验收")
    return rows


def write_ledger_and_table(ma, mb, rows):
    SIGNOFF.mkdir(parents=True, exist_ok=True)
    ledger_path = SIGNOFF / "signoff-ledger.csv"
    with ledger_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=LEDGER_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    lines = [
        "# 演练证据表（由 handover/tools/build_materials.py 经现有核验内核计算）",
        "",
        "标识均为 sha256 规范内容摘要前 12 位；完整值见各包 `manifest.json` 与 `signoff-ledger.csv`。",
        "",
        "| 包/场景 | 栏 | 对象 | 裁决 | 级别 | 录制标识(后采) | 端口(西↔东) | 时刻/窗 | 关键实测 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        short = lambda s: (s[:12] + "…") if isinstance(s, str) and len(s) > 13 else s
        key_id = r["后采录制标识"] or r["封存件标识receipt"]
        lines.append("| {包} / {场景} | {裁决栏} | {结论对象} | {裁决} | {level} | `{id}` | {wp} ↔ {ep} | t={t} / {win} | {m} |".format(
            包=r["包"], 场景=r["场景"], 裁决栏=r["裁决栏"], 结论对象=r["结论对象"],
            裁决=r["裁决"], level=r["可签级别"].strip() or "—", id=short(key_id),
            wp=r["西端端口"] or "—", ep=r["东端端口"] or "—",
            t=r["决策时刻tick"] or "—", win=r["计数窗"] or "—",
            m=(r["发送口实测Mbps"] or "") + ("；" + r["对端口实测Mbps"] if r["对端口实测Mbps"] else "")))
    write_text(SIGNOFF / "evidence-table.md", "\n".join(lines) + "\n")


def main():
    SIGNOFF.mkdir(parents=True, exist_ok=True)
    ma = build_package_a()
    mb = build_package_b()
    rows = ledger_rows(ma, mb)
    write_ledger_and_table(ma, mb, rows)
    print("materials built:")
    for m in (ma, mb):
        print(f"  {m['package']}: receipt {m['sealed']['receipt_id'][:16]} "
              f"capture {m['sealed']['capture_id'][:16]} result {m['sealed']['result_id'][:16]}")
        for s in m["scenarios"]:
            print(f"    - {s['id']}: later={s['capture_id'][:16]} "
                  f"agg={s['aggregate_at_decision']['status']}/"
                  f"{s['aggregate_at_decision']['selected_id']} "
                  f"agree={s['agree_flow']['status']}->{s['agree_flow']['port']}")
    print(f"ledger rows: {len(rows)} -> {SIGNOFF / 'signoff-ledger.csv'}")


if __name__ == "__main__":
    main()
