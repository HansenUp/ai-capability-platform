/** A link supplies filters only; it grants neither authorization nor evidence. */
export function auditFiltersFromLink(query: Record<string, unknown>) {
  const limits = {actor:128,action:64,object:128,since:64,until:64};
  const result = {actor:'',action:'',object:'',since:'',until:''};
  for (const key of Object.keys(limits) as (keyof typeof limits)[]) {
    const value = query[key];
    if (typeof value === 'string' && value.length <= limits[key] && !/[\u0000-\u001f\u007f]/.test(value)) result[key] = value.trim();
  }
  return result;
}
