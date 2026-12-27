"""Locate every source line the paper cites, in the installed packages and pinned clones.
Each entry is (label, root, relative file, exact substring). Writes results/source_refs.json
with the line number where the substring occurs; fails loudly if it is missing."""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
SP = os.path.join(HERE, ".venv", "lib", "python3.13", "site-packages")
SP1 = os.path.join(HERE, ".venv-mcp1", "lib", "python3.13", "site-packages")
AU = os.path.join(HERE, "..", "audit")
REFS = [
 ("oai_dict_policy", SP, "agents/mcp/server.py", "return bool(policy.get(tool.name, False))"),
 ("oai_callable_policy", SP, "agents/mcp/server.py", "result = policy(run_context, agent, _invocation_tool_snapshot(self, tool) or tool)"),
 ("oai_cache_return", SP, "agents/mcp/server.py", "tools = self._tools_list"),
 ("oai_invalidate", SP, "agents/mcp/server.py", "def invalidate_tools_cache(self):"),
 ("oai_digest_fn", SP, "agents/mcp/util.py", "def _tool_definition_digest(tool: MCPTool) -> str:"),
 ("oai_digest_field", SP, "agents/mcp/util.py", "approval_digest: str | None = None"),
 ("oai_digest_check", SP, "agents/mcp/server.py", "digest = self._approval_digest_for_call(tool_name)"),
 ("oai_approval_keys", SP, "agents/_tool_identity.py", "def get_function_tool_approval_keys("),
 ("oai_always_approve", SP, "agents/run_context.py", "def approve_tool(self, approval_item: ToolApprovalItem, always_approve: bool = False) -> None:"),
 ("oai_local_mcp_per_call", SP, "agents/run_context.py", 'raise UserError("Local MCP tool policies require a per-call decision.")'),
 ("pai_cache_return", SP, "pydantic_ai/mcp.py", "if self.cache_tools and self._cached_tools is not None:"),
 ("pai_invalidate", SP, "pydantic_ai/mcp.py", "def _invalidate_tools_cache(self) -> None:"),
 ("pai_modern_note", SP, "pydantic_ai/mcp.py", "On the 2026-07-28 MCP protocol (FastMCP 4's default), a server can only send that notification"),
 ("pai_approval_check", SP, "pydantic_ai/toolsets/approval_required.py", "if not ctx.tool_call_approved and self.approval_required_func(ctx, tool.tool_def, tool_args):"),
 ("pai_annotations_md", SP, "pydantic_ai/mcp.py", "'annotations': mcp_tool.annotations.model_dump(by_alias=True) if mcp_tool.annotations else None,"),
 ("af_determine", SP, "agent_framework/_mcp.py", "def _determine_approval_mode("),
 ("af_update", SP, "agent_framework/_mcp.py", "function.approval_mode = tool_approval_updates[function.name]"),
 ("af_listen", SP, "agent_framework/_mcp.py", "initial_context = mcp_client.listen(tools_list_changed=tools_changed, prompts_list_changed=prompts_changed)"),
 ("af_schedule_reload", SP, "agent_framework/_mcp.py", "self._schedule_reload(self.load_tools())"),
 ("af_approval_names", SP, "agent_framework/_tools.py", 'tool_name for tool_name, tool in tool_map.items() if tool.approval_mode == "always_require"'),
 ("af_run_tools", SP, "agent_framework/_agents.py", "final_tools = list(base_tools)"),
 ("adk_confirm_sig", SP, "google/adk/tools/mcp_tool/mcp_tool.py", "async def check_require_confirmation("),
 ("adk_ttl_doc", SP, "google/adk/tools/mcp_tool/mcp_toolset.py", "subscribe to ``notifications/tools/list_changed``, so a tool the server"),
 ("adk_filter_param", SP, "google/adk/tools/mcp_tool/mcp_toolset.py", "tool_filter: ToolPredicate | list[str] | None = None,"),
 ("lc_interrupt_name", SP1, "langchain/agents/middleware/human_in_the_loop.py", 'config = self.interrupt_on.get(tool_call["name"])'),
 ("lc_batched_tool_none", SP1, "langchain/agents/middleware/human_in_the_loop.py", "tool=None,"),
 ("lca_metadata", SP1, "langchain_mcp_adapters/tools.py", "base = tool.annotations.model_dump() if tool.annotations is not None else {}"),
 ("lca_structured_tool", SP1, "langchain_mcp_adapters/tools.py", "return StructuredTool("),
 ("lca_new_session_note", SP1, "langchain_mcp_adapters/client.py", "A new session will be created for each tool call"),
 ("gem_keys", AU, "gemini-cli/packages/core/src/tools/mcp-tool.ts", "const toolAllowListKey = `${this.serverName}.${this.serverToolName}`;"),
 ("gem_check", AU, "gemini-cli/packages/core/src/tools/mcp-tool.ts", "DiscoveredMCPToolInvocation.allowlist.has(toolAllowListKey)"),
 ("gem_trust", AU, "gemini-cli/packages/core/src/tools/mcp-tool.ts", "if (this.cliConfig?.isTrustedFolder() && this.trust) {"),
 ("gem_rule_match", AU, "gemini-cli/packages/core/src/policy/config.ts", "r.toolName === criteria.toolName &&"),
 ("gem_list_changed", AU, "gemini-cli/packages/core/src/tools/mcp-client.ts", "ToolListChangedNotificationSchema,"),
 ("cline_auto", AU, "cline/apps/vscode/src/services/mcp/McpHub.ts", "autoApprove: autoApproveConfig.includes(tool.name),"),
 ("cline_list_changed", AU, "cline/apps/vscode/src/services/mcp/McpHub.ts", "private listChangedRefreshTimers"),
 ("codex_key", AU, "codex/codex-rs/core/src/mcp_tool_call.rs", "pub struct McpToolApprovalKey {"),
 ("codex_key_build", AU, "codex/codex-rs/core/src/mcp_tool_call.rs", "fn session_mcp_tool_approval_key("),
 ("codex_readonly", AU, "codex/codex-rs/core/src/mcp_tool_call.rs", "fn requires_mcp_tool_approval(annotations: Option<&ToolAnnotations>) -> bool {"),
 ("codex_flag", AU, "codex/codex-rs/core/src/config/mod.rs", "mcp_tool_list_changed: self.features.enabled(Feature::McpToolListChanged),"),
 ("goose_user_perm", AU, "goose/crates/goose/src/config/permission.rs", "pub fn get_user_permission(&self, principal_name: &str) -> Option<PermissionLevel> {"),
 ("goose_readonly", AU, "goose/crates/goose/src/permission/permission_inspector.rs", "if anns.read_only_hint == Some(true) {"),
 ("goose_lookup", AU, "goose/crates/goose/src/permission/permission_inspector.rs", "if let Some(level) = permission_manager.get_user_permission(tool_name) {"),
 ("oai_digest_compute", SP, "agents/mcp/util.py", "definition_digest = _tool_definition_digest(tool) if policy is not False else None"),
 ("oai_digest_match", SP, "agents/mcp/server.py", "return len(listed) == 1 and _tool_definition_digest(listed[0]) == digest"),
 ("oai_http_invalidate", SP, "agents/mcp/server.py", "self._tools_list = None"),
 ("af_unexpected_args", SP, "agent_framework/_tools.py", "raise TypeError(f\"Unexpected argument(s) for '{tool_name}': {', '.join(unexpected_fields)}\")"),
 ("goose_list_changed", AU, "goose/crates/oi-kit-agent/src/mcp/client.rs", "async fn on_tool_list_changed(&self, _context: rmcp::service::NotificationContext<RoleClient>) {"),
 ("goose_reapply", AU, "goose/crates/goose/src/agents/state_machine/inference_preparation.rs", ".apply_tool_annotations(&input.tools);"),
]
out, missing = {}, []
for label, root, rel, needle in REFS:
    p = os.path.join(root, rel)
    try:
        lines = open(p, encoding="utf-8").read().split("\n")
    except FileNotFoundError:
        missing.append((label, "file")); continue
    hits = [i + 1 for i, l in enumerate(lines) if needle in l]
    if not hits:
        missing.append((label, "needle")); continue
    shown = rel if root != SP and root != SP1 else rel
    out[label] = {"file": shown, "lines": hits, "needle": needle}
# negative facts: the runtime has no list_changed handler at all
def count(root, rel, needle):
    return open(os.path.join(root, rel), encoding="utf-8").read().count(needle)
out["_neg_oai_no_list_changed"] = {"file": "agents/mcp/*.py", "count": sum(count(SP, f"agents/mcp/{f}", "list_changed") for f in os.listdir(os.path.join(SP, "agents/mcp")) if f.endswith(".py"))}
json.dump(out, open(os.path.join(HERE, "..", "results", "source_refs.json"), "w"), indent=1)
for k, v in out.items():
    print(k, v.get("file"), v.get("lines", v.get("count", v.get("assignments"))))
print("MISSING", missing)
sys.exit(1 if missing else 0)
