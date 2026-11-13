/** 审批队列只接纳最小定位字段，不把目录响应当作批准或完整Run读取授权。 */
export interface ApprovalInboxRow { run_id: string; agent_id: string; state: "auth-required" }
export interface ApprovalInboxPage { items: ApprovalInboxRow[]; next_cursor: string | null }
export function approvalInboxPage(value: unknown, previousCursor: string | null = null): ApprovalInboxPage {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("审批队列响应无效");
  const body = value as Record<string, unknown>;
  if (!Array.isArray(body.items) || body.items.length > 20 || (body.next_cursor !== null &&
    (typeof body.next_cursor !== "string" || !body.next_cursor || body.next_cursor.length > 512 || body.next_cursor === previousCursor))) throw new Error("审批队列分页无效");
  const seen = new Set<string>();
  const items = body.items.map((value: unknown): ApprovalInboxRow => {
    if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("审批队列条目无效");
    const row = value as Record<string, unknown>;
    if (typeof row.run_id !== "string" || !row.run_id.trim() || row.run_id.length > 128 || typeof row.agent_id !== "string" || !row.agent_id.trim() || row.agent_id.length > 64 || row.state !== "auth-required" || seen.has(row.run_id)) throw new Error("审批队列范围或条目无效");
    seen.add(row.run_id);
    return { run_id: row.run_id, agent_id: row.agent_id, state: "auth-required" };
  });
  return { items, next_cursor: body.next_cursor as string | null };
}
