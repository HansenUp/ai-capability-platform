/**
 * 质量回归准入拒绝留痕的**只读**视图模型（冻结判据 C-SEL-12 补偿项 R2）。
 *
 * 响应来自 Console 的只读转发 `GET /console/quality/regressions/admission-denials`
 * （Runtime 权威行为 `t_audit.quality.regression.admission_denied`）。
 * 这里只做形状校验与展示投影：不写、不缓存、不改写；协议/动作不符或条目不可归因时
 * **抛错**，绝不返回空列表冒充"没有拒绝"。
 */
export const DENIAL_PROTOCOL = 'quality-admission-denied-v1';
export const DENIAL_ACTION = 'quality.regression.admission_denied';
export const DENIAL_LIMIT_MAX = 200;

export interface DenialTrailItem {
  id: number;
  ts: string;
  object: string;
  result: string;
  detail: Record<string, unknown>;
}

export interface DenialTrailRow {
  key: string;
  time: string;
  object: string;
  reason: string;
  stage: string;
  purpose: string;
  zeroSideEffects: string;
}

const record = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : null;

const text = (value: unknown, max = 512): string =>
  typeof value === 'string' && value.length > 0 && value.length <= max ? value : '';

export function parseDenialTrail(value: unknown): DenialTrailItem[] {
  const body = record(value);
  if (!body) throw new Error('准入拒绝留痕响应不是有效对象，读取失败。');
  if (body.protocol !== DENIAL_PROTOCOL) throw new Error('准入拒绝留痕协议不匹配，读取失败。');
  if (body.action !== DENIAL_ACTION) throw new Error('准入拒绝留痕动作不匹配，读取失败。');
  if (!Array.isArray(body.items)) throw new Error('准入拒绝留痕条目列表缺失，读取失败。');
  return body.items.map((raw, index) => {
    const item = record(raw);
    if (!item) throw new Error(`准入拒绝留痕第 ${index + 1} 条不是有效对象，读取失败。`);
    if (!Number.isSafeInteger(item.id) || Number(item.id) < 1) throw new Error(`准入拒绝留痕第 ${index + 1} 条缺少有效 id，读取失败。`);
    const ts = text(item.ts, 64);
    const object = text(item.object, 128);
    const result = text(item.result, 16);
    if (!ts || !object || !result) throw new Error(`准入拒绝留痕第 ${index + 1} 条缺少时间/对象/结果，读取失败。`);
    const detail = record(item.detail);
    if (detail === null && item.detail !== null && item.detail !== undefined) {
      throw new Error(`准入拒绝留痕第 ${index + 1} 条 detail 不可解析，读取失败。`);
    }
    return { id: Number(item.id), ts, object, result, detail: detail ?? {} };
  });
}

const stageLabels: Record<string, string> = {
  start: '启动前置拒绝（零行，无回归记录）',
  child: '子任务派发前拒绝（父/子行已存在，未派发）',
};

const purposeLabels: Record<string, string> = {
  regression_child: '质量回归子任务准入',
};

function displayTime(ts: string): string {
  const match = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})/.exec(ts);
  return match ? `${match[1]} ${match[2]}` : ts;
}

function zeroSideEffects(detail: Record<string, unknown>): string {
  if (typeof detail.zero_side_effects === 'boolean') return detail.zero_side_effects ? '是（未创建任何行）' : '否（仅本请求父/子行）';
  return '未提供（保持未知，不推断）';
}

export function denialRows(items: DenialTrailItem[]): DenialTrailRow[] {
  return items.map(item => {
    const stage = text(item.detail.stage, 16);
    const purpose = text(item.detail.purpose, 32);
    return {
      key: String(item.id),
      time: displayTime(item.ts),
      object: item.object,
      reason: text(item.detail.reason_code, 64) || item.result,
      stage: stage ? (stageLabels[stage] ?? stage) : '未标注（保持未知）',
      purpose: purpose ? (purposeLabels[purpose] ?? purpose) : '未标注（保持未知）',
      zeroSideEffects: zeroSideEffects(item.detail),
    };
  });
}

/**
 * 只读区块的五种展示状态。关键约束：`failed` 与 `empty` 必须是不同状态和不同文案，
 * 失败绝不能渲染成"暂无拒绝记录"。
 */
export type DenialViewKind = 'need_token' | 'loading' | 'failed' | 'empty' | 'items';

export interface DenialViewState {
  kind: DenialViewKind;
  message: string;
}

export function denialViewState(input: { busy: boolean; loaded: boolean; error: string; rowCount: number }): DenialViewState {
  const error = typeof input.error === 'string' ? input.error.trim() : '';
  if (error) return { kind: 'failed', message: error };
  if (input.busy) return { kind: 'loading', message: '正在读取准入拒绝留痕…' };
  if (input.loaded && input.rowCount > 0) return { kind: 'items', message: '' };
  if (input.loaded) return { kind: 'empty', message: '暂无拒绝记录（本次读取成功）。' };
  return { kind: 'need_token', message: '需令牌读取：未取得实际响应前不显示为“暂无记录”。' };
}
