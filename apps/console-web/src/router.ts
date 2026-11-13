/**
 * Console 路由：双工作台 —— /manage/*（管理侧；不用 /admin，避免与开发代理的 /admin → Runtime 冲突，刷新页面时被转发）与 /chat（使用侧）。
 * V1.2 范围内不含工作流画布。
 */
import { createRouter, createWebHistory } from "vue-router";
export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", redirect: "/manage/agents" },                                 // 默认进入 Agent 管理
    { path: "/manage/overview", component: () => import("./views/ExperienceHome.vue") },
    { path: "/manage/evaluations", meta: {domain:"observe"}, component: () => import("./views/Evaluations.vue") },
    { path: "/manage/scenarios", component: () => import("./views/BusinessScenarios.vue") },
    { path: "/manage/query-workspace", component: () => import("./views/BusinessQueries.vue") },
    { path: "/manage/agents", meta: {domain:"console"}, component: () => import("./views/Agents.vue") },
    { path: "/manage/builder", meta: {domain:"console"}, component: () => import("./views/AgentBuilder.vue") },
    { path: "/manage/builder-assistant", meta: {domain:"console"}, component: () => import("./views/BuilderAssistant.vue") },
    { path: "/manage/releases", meta: {domain:"console"}, component: () => import("./views/AgentLifecycle.vue"), props: route => ({releaseOnly:true,agent:typeof route.query.agent==="string"?route.query.agent:undefined,version:typeof route.query.version==="string"?route.query.version:undefined}) },
    { path: "/manage/draft-debug", meta: {domain:"console"}, component: () => import("./views/DraftDebug.vue") },
    { path: "/manage/recovery", meta: {domain:"console"}, component: () => import("./views/RecoveryDrill.vue") },
    { path: "/manage/tenant", meta: {domain:"console"}, component: () => import("./views/TenantAdministration.vue") },
    { path: "/manage/lifecycle", meta: {domain:"console"}, component: () => import("./views/LifecycleBatches.vue") },
    { path: "/manage/debug-preflight", meta: {domain:"console"}, component: () => import("./views/AgentDebugPreparation.vue") },
    { path: "/manage/debug", meta: {domain:"console"}, component: () => import("./views/Chat.vue"), props: {studioMode:"debug"} },
    { path: "/manage/approvals", meta: {domain:"console"}, component: () => import("./views/Chat.vue"), props: {studioMode:"approval"} },
    { path: "/manage/audit", meta: {domain:"console"}, component: () => import("./views/Audit.vue") },
    { path: "/manage/advanced-agent", meta: {domain:"console"}, component: () => import("./views/AgentLifecycle.vue") },
    { path: "/manage/design-scope", component: () => import("./views/DesignScope.vue") }, // Agent 版本：创建 / 发布
    { path: "/manage/node-control", meta: {domain:"node"}, component: () => import("./views/NodeControl.vue") },
    { path: "/manage/nodes", meta: {domain:"node"}, component: () => import("./views/Nodes.vue") },   // 节点与路由表
    { path: "/manage/knowledge", meta: {domain:"gateway"}, component: () => import("./views/RagKnowledge.vue") },
    { path: "/manage/skills", meta: {domain:"gateway"}, component: () => import("./views/Skills.vue") }, // Skill 审核：扫描 / 评测结果、审批、吊销（S9）+ 录入提交入口（C1）
    { path: "/manage/capabilities", meta: {domain:"gateway"}, component: () => import("./views/CapabilityCatalog.vue") }, // 统一能力目录：工具/Skill/知识库三Tab + MCP注册卡（C1，唯一新增路由）
    { path: "/manage/directory", meta: {domain:"identity"}, component: () => import("./views/Directory.vue") },
    { path: "/manage/runs", component: () => import("./views/Runs.vue") },
    { path: "/manage/queries", component: () => import("./views/QueryWorkbench.vue") },
    { path: "/manage/order-amount-compare", component: () => import("./views/OrderAmountCompare.vue") },
    { path: "/manage/order-compare", component: () => import("./views/OrderCompare.vue") },
    { path: "/manage/order-groups", component: () => import("./views/OrderGroups.vue") },
    { path: "/manage/order-counts", component: () => import("./views/OrderCounts.vue") },
    { path: "/manage/data-views", meta: {domain:"gateway"}, component: () => import("./views/DataViews.vue") },
    { path: "/manage/alerts", meta: {domain:"observe"}, component: () => import("./views/Alerts.vue") },
    { path: "/manage/operations", meta: {domain:"observe"}, component: () => import("./views/Operations.vue") },
    { path: "/manage/owner-operations", component: () => import("./views/OwnerOperations.vue") },
    { path: "/im-inbox", component: () => import("./views/DingTalkInbox.vue") },
    { path: "/observe-inbox", component: () => import("./views/ObservationInbox.vue") },
    { path: "/mcp-host", meta: {domain:"gateway"}, component: () => import("./views/A2AHost.vue"), props: { mcp: true } },
    { path: "/a2a-host", component: () => import("./views/A2AHost.vue") },
    { path: "/a2a-task", component: () => import("./views/A2ATask.vue") },
    { path: "/chat", component: () => import("./views/Chat.vue") },           // 使用侧：嵌入 <ai-assistant> 调试对话
  ],
});
