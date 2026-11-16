import { inject, watch, type Ref } from "vue";
import { demoContextKey, type DemoContext } from "./demo-context";

/**
 * 本地隔离演示：把显式选择的演示主体令牌预填到页面令牌字段。
 *
 * 只解决"每次都要手工粘贴 JWT"的可用性问题，不改变任何鉴权语义：
 * - 仅在演示身份可用时生效（VITE_ISOLATED_DEMO=1 且 `/__demo/info` 读取成功）；生产/普通开发态不注入。
 * - 只填空字段，或覆盖上一次由本函数写入的值；用户手工输入的内容不被改写。
 * - 只预填，不代替页面原有的"应用身份／核验身份"显式动作；令牌只在内存，不写浏览器存储。
 * - 切换演示主体即替换为新主体令牌；清空选择即清空由演示写入的字段。
 */
export function useDemoTokens(...fields: Ref<string>[]): DemoContext | null {
  const demo = inject(demoContextKey, null);
  if (!demo) return null;
  const written = new WeakMap<Ref<string>, string>();
  watch(
    [() => demo.ready.value, () => demo.role.value],
    ([ready, role]) => {
      const token = ready && role ? demo.token() : "";
      for (const field of fields) {
        const previous = written.get(field) ?? "";
        if (field.value && field.value !== previous) continue; // 用户手工填写，保持不动
        field.value = token;
        written.set(field, token);
      }
    },
    { immediate: true },
  );
  return demo;
}
