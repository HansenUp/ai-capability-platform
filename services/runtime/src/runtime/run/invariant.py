"""Reconstructability invariant: every message the model can see must be rebuildable from the
append-only event log. Checked before each model request; a mismatch refuses the call.
（可重建性不变量：模型能看到的每一条消息都必须能够从追加写事件日志中重新构建出来。该不变量
在每次向模型发起请求前都会被校验一次；一旦不匹配（说明历史被意外篡改或与日志脱节），
直接拒绝本次模型调用，防止不可审计/不可重放的上下文被发送给模型。）
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from ai_contract import RunEvent, RunEventType


class InvariantViolation(RuntimeError):
    """当"即将发送给模型的历史"与"从事件日志重建的历史"不一致时抛出。"""

    pass


def message_hash(messages: list[dict[str, Any]]) -> str:
    """对消息列表做规范化 JSON 序列化（按 key 排序、无多余空白）后取 SHA-256 哈希，用于比较等价性。"""
    canon = json.dumps(messages, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


INITIAL_MESSAGES_HASH = "initial_messages_hash"  # RUN_CREATED 中初始消息指纹的键名


def check_initial(log: list[RunEvent], initial_messages: list[dict[str, Any]]) -> None:
    """初始消息与事件日志绑定：RUN_CREATED 记录了初始消息指纹（initial_messages_hash）时，传入的初始消息必须与之一致，
    否则抛 InvariantViolation——续跑由客户端回传初始消息，若不校验，重建出的历史虽能通过 check（两边用的是同一份
    初始消息），却已不是这个 Run 当初的上下文。

    兼容：S5 之前创建的 Run 的 RUN_CREATED 没有该字段，无从比对，放行（行为与此前一致）。"""
    created = next((e for e in log if e.type == RunEventType.RUN_CREATED), None)
    expected = created.payload.get(INITIAL_MESSAGES_HASH) if created is not None else None
    if expected is None:
        return
    actual = message_hash(initial_messages)
    if actual != expected:
        raise InvariantViolation(f"initial messages do not match this run ({actual[:8]} != {str(expected)[:8]})")


def _artifact_id(value: Any) -> str | None:
    """Use exactly the read_artifact tool's canonical, run-local 32-hex reference shape."""
    if not isinstance(value, str):
        return None
    candidate = value.removeprefix("artifact://")
    return candidate if re.fullmatch(r"[0-9a-f]{32}", candidate) is not None else None


def rebuild_messages(
    log: list[RunEvent], initial_messages: list[dict[str, Any]], *, sources: list[str] | None = None
) -> list[dict[str, Any]]:
    """Deterministically rebuild the model-visible message list from the event log.
    （确定性地从事件日志重建模型可见的消息列表：从初始消息出发，按日志顺序依次应用
    上下文压缩、模型响应、工具请求、工具结果四类事件，得到与当时驱动循环中完全一致的历史。）

    并行工具调用（Contract V1.4，S9）：TOOL_REQUESTED 带 batch{id, index, size} 的同批调用重建为一条
    ``{"role": "assistant", "tool_uses": [...], "reasoning"?}``（按 index；reasoning 取 index 0 的调用），其后的工具结果
    按 index 排列——与 toolbroker.handle_batch 实时写入的历史同形，与结果实际落日志的先后无关。
    上下文压缩（DEF-2）：CONTEXT_COMPACTED 把当前历史的前 upto_index 条替换为一条压缩摘要系统消息。
    sources为可选输出：按同一消息对象的真实事件来源给出history/skills/retrieval。
    外部初始消息与压缩摘要始终history，不能通过伪造call_id或tool_use冒充检索/Skill正文。
    read_artifact仅继承同Run之前真实TOOL_RESULT.output_ref的来源；未知/外部/跨Run引用仍history。
    """
    msgs: list[dict[str, Any]] = list(initial_messages)
    batches: dict[str, dict[str, Any]] = {}  # batch id → 批消息（assistant tool_uses）
    batch_of: dict[str, tuple[str, int]] = {}  # call_id → (batch id, index)
    placed: dict[str, list[int]] = {}  # batch id → 已放入历史的结果 index（升序）
    call_sources: dict[tuple[str, str], str] = {}  # Only actual TOOL_REQUESTED events establish provenance.
    artifact_sources: dict[tuple[str, str], str] = {}  # Only actual TOOL_RESULT.output_ref, scoped to this Run.
    # Retain the exact object with its source. Identity survives batch reordering and
    # compaction; equal/forged initial messages sharing a call_id never inherit it.
    result_sources: dict[int, tuple[dict[str, Any], str]] = {}
    for ev in log:
        if ev.type == RunEventType.CONTEXT_COMPACTED:
            # 上下文被压缩：丢弃 upto_index 之前的原始消息，替换为一条压缩摘要系统消息。
            compacted_upto = int(ev.payload.get("upto_index", 0))
            summary = ev.payload.get("summary", "")
            msgs = [{"role": "system", "content": f"[compacted summary] {summary}"}] + msgs[compacted_upto:]
        elif ev.type == RunEventType.MODEL_RESPONSE and ev.payload.get("text"):
            msgs.append({"role": "assistant", "content": ev.payload["text"]})
        elif ev.type == RunEventType.TOOL_REQUESTED:
            use = {"call_id": ev.payload["call_id"], "name": ev.payload["tool"], "input": ev.payload.get("input", {})}
            name = use["name"]
            source = "history"
            if name in {"load_skill", "read_skill_file"}:
                source = "skills"
            elif name in {"knowledge.search", "data.query"}:
                source = "retrieval"
            elif name == "read_artifact" and isinstance(use["input"], dict):
                artifact_id = _artifact_id(use["input"].get("ref"))
                if artifact_id is not None:
                    source = artifact_sources.get((ev.run_id, artifact_id), "history")
            call_sources[(ev.run_id, use["call_id"])] = source
            batch = ev.payload.get("batch")
            if isinstance(batch, dict) and batch.get("id") is not None:
                bid, index = str(batch["id"]), int(batch.get("index", 0))
                batch_of[use["call_id"]] = (bid, index)
                bmsg = batches.get(bid)
                if bmsg is None:
                    bmsg = batches[bid] = {"role": "assistant", "tool_uses": []}
                    msgs.append(bmsg)
                    placed[bid] = []
                indexes = [batch_of[u["call_id"]][1] for u in bmsg["tool_uses"]]
                bmsg["tool_uses"].insert(sum(1 for i in indexes if i < index), use)
                if index == 0 and ev.payload.get("reasoning"):
                    bmsg["reasoning"] = ev.payload["reasoning"]
                continue
            msg: dict[str, Any] = {"role": "assistant", "tool_use": use}
            if ev.payload.get("reasoning"):
                # 产生该调用的那一轮带思维链时，reasoning 随 tool_use 消息一起重建（与 toolbroker 写历史的约定一致）。
                msg["reasoning"] = ev.payload["reasoning"]
            msgs.append(msg)
        elif ev.type == RunEventType.TOOL_RESULT:
            # 工具结果优先使用 output_ref（外置引用），没有外置时才回退到内联的 output 内容。
            result = {"role": "tool", "call_id": ev.payload["call_id"], "content": ev.payload.get("output_ref") or ev.payload.get("output")}
            source = call_sources.get((ev.run_id, ev.payload["call_id"]), "history")
            artifact_id = _artifact_id(ev.payload.get("output_ref"))
            if artifact_id is not None:
                artifact_sources[(ev.run_id, artifact_id)] = source
            result_sources[id(result)] = (result, source)
            located = batch_of.get(ev.payload["call_id"])
            if located is None or located[0] not in batches:
                msgs.append(result)
                continue
            bid, index = located
            try:
                start = next(i for i in range(len(msgs) - 1, -1, -1) if msgs[i] is batches[bid]) + 1
            except StopIteration:  # 批消息已被压缩进摘要（不会发生：压缩不拆同批），按普通结果追加
                msgs.append(result)
                continue
            before = sum(1 for i in placed[bid] if i < index)
            msgs.insert(start + before, result)
            placed[bid] = sorted([*placed[bid], index])
    if sources is not None:
        sources.clear()
        for message in msgs:
            origin = result_sources.get(id(message))
            sources.append(origin[1] if origin is not None and origin[0] is message else "history")
    return [dict(m, tool_uses=list(m["tool_uses"])) if "tool_uses" in m else m for m in msgs]


def check(log: list[RunEvent], initial_messages: list[dict[str, Any]], about_to_send: list[dict[str, Any]]) -> str:
    """Return the hash if `about_to_send` equals the rebuilt history, else raise InvariantViolation.
    （校验即将发送给模型的 about_to_send 是否与"从日志重建的历史"完全一致；一致则返回其哈希值
    （供调用方记录到 MODEL_REQUEST 事件中），不一致则抛出 InvariantViolation。）
    """
    rebuilt = rebuild_messages(log, initial_messages)
    h1, h2 = message_hash(rebuilt), message_hash(about_to_send)
    if h1 != h2:
        raise InvariantViolation(f"model-visible context not reconstructable from event log ({h1[:8]} != {h2[:8]})")
    return h2
