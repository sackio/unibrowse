import { z } from "zod";

/**
 * Multi-tab Tool Schemas - Phase 4 Complete ✅
 *
 * ALL 72 tools now support the tabTarget parameter (except WaitTool and legacy tab management tools).
 *
 * Tools supporting tabTarget (68 tools):
 * - Navigation & Common: Navigate, GoBack, GoForward, PressKey, Scroll, ScrollToElement
 * - Interaction: Click, Drag, Hover, Type, SelectOption, FillForm, SubmitForm
 * - Information: Snapshot, Screenshot, Evaluate, GetConsoleLogs, GetNetworkLogs
 * - DOM Exploration: QueryDOM, GetVisibleText, GetComputedStyles, CheckVisibility,
 *   GetAttributes, CountElements, GetPageMetadata, GetFilteredAriaTree,
 *   FindByText, GetFormValues, CheckElementState
 * - Interaction Log: GetInteractions, PruneInteractions, SearchInteractions
 * - Cookies: GetCookies, SetCookie, DeleteCookie, ClearCookies
 * - Downloads: DownloadFile, GetDownloads, CancelDownload, OpenDownload
 * - Clipboard: GetClipboard, SetClipboard
 * - History: SearchHistory, GetHistoryVisits, DeleteHistory, ClearHistory
 * - System Info: GetVersion, GetSystemInfo, GetBrowserInfo
 * - Network: GetNetworkState, SetNetworkConditions, ClearCache
 * - Bookmarks: GetBookmarks, CreateBookmark, DeleteBookmark, SearchBookmarks
 * - Extensions: ListExtensions, GetExtensionInfo, EnableExtension, DisableExtension
 * - Macros: StoreMacro, ListMacros, ExecuteMacro, UpdateMacro, DeleteMacro
 * - Realistic Input: RealisticMouseMove, RealisticClick, RealisticType
 * - Request User Action: RequestUserAction
 * - Multi-tab Management: ListAttachedTabs, SetTabLabel, DetachTab, GetActiveTab
 *
 * Tools NOT supporting tabTarget (5 tools - global operations):
 * - WaitTool: Timing utility, not tab-specific
 * - ListTabsTool: Lists all browser tabs globally
 * - SwitchTabTool: Switches active Chrome tab
 * - CreateTabTool: Creates new Chrome tab
 * - CloseTabTool: Closes a Chrome tab
 * - CreateWindowTool: Creates new browser window
 */

const ElementSchema = z.object({
  element: z
    .string()
    .describe(
      "Human-readable element description used to obtain permission to interact with the element"
    ),
  ref: z
    .string()
    .describe("Exact target element reference from the page snapshot"),
});

// Schema for optional tab targeting (used across all browser automation tools).
// The `agent` and `takeover` fields here drive the tab-reservation system:
// when an agent passes `agent: "<name>"` on browser_create_tab / browser_attach_tab,
// that tab becomes RESERVED to that agent — other agents calling control tools
// on the same tab while supplying a different `agent` get a `tab-reserved` error
// listing the current owner. They can retry the same call with `takeover: true`
// to forcibly transfer ownership (logged in the tab's history). Callers that do
// NOT supply `agent` get the legacy free-for-all behavior, so existing macros
// and scripts keep working unchanged.
const TabTargetSchema = z.object({
  tabTarget: z
    .union([z.number(), z.string()])
    .optional()
    .describe(
      "Optional tab identifier — must be a tab ID or label from browser_list_attached_tabs (NOT a Chrome tab ID from browser_list_tabs). " +
      "If not provided, uses the last-used attached tab. " +
      "Use browser_create_tab or browser_attach_tab to attach a tab before targeting it."
    ),
  agent: z
    .string()
    .optional()
    .describe(
      "Your agent identifier (e.g. your ATC session name: \"shopping\", \"ha\", \"unibrowse\"). " +
      "When supplied on browser_create_tab/browser_attach_tab, reserves the tab to you so other " +
      "agents can't hijack it. When supplied on control tools (navigate/evaluate/click/etc.), the " +
      "server checks ownership and returns a tab-reserved error if a different agent owns the tab. " +
      "Omit for legacy free-for-all behavior (any caller can drive the tab)."
    ),
  takeover: z
    .boolean()
    .optional()
    .describe(
      "Set true to forcibly take over a tab currently reserved by a different agent. The takeover " +
      "is recorded in the tab's reservation history. Requires `agent` to be set. Use sparingly — " +
      "intended for cleanup when the prior owner has died or you genuinely need the tab back."
    ),
  extensionId: z
    .string()
    .optional()
    .describe(
      "Pin this call to a specific extension (host Chrome vs container chromium). Get the id from " +
      "browser_launch_isolated_chrome's response or browser_list_attached_tabs's `extensions` array. " +
      "Omit when only one extension is connected, or when tabTarget refers to a tab the server has " +
      "already routed via TAB_ATTACHED."
    ),
});

// Standalone extensionId field for tools that don't take TabTarget but still
// need to be routed when multiple extensions are connected (browser_list_tabs,
// browser_switch_tab, browser_create_tab, browser_close_tab — all operate on
// a specific Chrome instance's tab registry).
const ExtensionIdSchema = z.object({
  extensionId: z
    .string()
    .optional()
    .describe(
      "Pin this call to a specific extension. Required when multiple extensions are connected; " +
      "if omitted in single-extension mode the only registered extension is used. Get the id from " +
      "browser_launch_isolated_chrome's response or browser_list_attached_tabs's `extensions` array."
    ),
});

// Schema for optional frame targeting (iframes within a page)
const FrameTargetSchema = z.object({
  frameTarget: z
    .string()
    .optional()
    .describe(
      "Optional frame identifier to operate inside an iframe. " +
      "Accepts a CDP frameId string from browser_list_frames, or a CSS selector of an " +
      "<iframe> element (e.g. '#checkout-frame', 'iframe[name=\"payment\"]'). " +
      "Nameless iframes without a stable selector must use frameId from browser_list_frames. " +
      "⛔ SAME-ORIGIN IFRAMES ONLY. A cross-origin iframe is out-of-process under Chrome's " +
      "site isolation and browser_list_frames does not list it, so there is no frameId to " +
      "pass and no selector that will resolve to one — MEASURED 2026-09-11. " +
      "If omitted, operates on the main frame."
    ),
});

// Schema for optional token limiting (used across all tools to control response size)
const MaxTokensSchema = z.object({
  max_tokens: z
    .number()
    .positive()
    .optional()
    .describe(
      "Optional maximum tokens for response output (default: 25000). " +
      "Claude Code's default MCP tool response limit is 25,000 tokens. " +
      "Use this to control response size for large outputs (snapshots, screenshots, logs, etc.). " +
      "Set to a lower value to reduce response size or higher value if MAX_MCP_OUTPUT_TOKENS env var is increased."
    ),
});

export const NavigateTool = z.object({
  name: z.literal("browser_navigate"),
  description: z.literal("Navigate to a URL. WHEN tabTarget IS OMITTED, A NEW TAB IS CREATED at the URL (in the background) instead of reusing whichever tab was most recently used — this prevents cross-agent collisions on a shared unibrowse server. The new tab is auto-attached and becomes this caller's last-used tab so a subsequent browser_evaluate / browser_click / etc. without tabTarget hits it. Pass an explicit tabTarget to navigate an existing attached tab. Pass focus=true to bring the auto-created tab to front (default background)."),
  arguments: z.object({
    url: z.string().describe("The URL to navigate to"),
    focus: z.boolean().optional().describe("Only used when tabTarget is omitted (auto-create path). Bring the new tab to front (default: false — opens in background)."),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const GoBackTool = z.object({
  name: z.literal("browser_go_back"),
  description: z.literal("Go back to the previous page"),
  arguments: TabTargetSchema.merge(MaxTokensSchema),
});

export const GoForwardTool = z.object({
  name: z.literal("browser_go_forward"),
  description: z.literal("Go forward to the next page"),
  arguments: TabTargetSchema.merge(MaxTokensSchema),
});

export const WaitTool = z.object({
  name: z.literal("browser_wait"),
  description: z.literal("Wait for a specified time in seconds. Takes `time`; `seconds` is accepted as an alias."),
  arguments: z.object({
    time: z.number().optional().describe("The time to wait in seconds (default: 1)"),
    // ⭐ Alias, not redundancy. zod strips an unknown key, so a caller writing
    // `seconds: 8` previously got the silent `time` default of 1 and a response
    // reading "Waited for 1 seconds" — truthful, and indistinguishable from a
    // broken tool. Measured 2026-10-16: cost five wasted calls and a filed bug
    // before the schema was read. Accepting both names removes the trap rather
    // than documenting it. Same two-names idiom as browser_switch_tab.
    seconds: z.number().optional().describe("Alias for `time`."),
  }).merge(MaxTokensSchema),
});

export const PressKeyTool = z.object({
  name: z.literal("browser_press_key"),
  description: z.literal("Press a key on the keyboard"),
  arguments: z.object({
    key: z
      .string()
      .describe(
        "Name of the key to press or a character to generate, such as `ArrowLeft` or `a`"
      ),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const ScrollTool = z.object({
  name: z.literal("browser_scroll"),
  description: z.literal("Scroll the page by a specific amount in pixels"),
  arguments: z.object({
    x: z.number().optional().describe("Horizontal scroll amount in pixels (positive = right, negative = left). Default: 0"),
    y: z.number().describe("Vertical scroll amount in pixels (positive = down, negative = up)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const ScrollToElementTool = z.object({
  name: z.literal("browser_scroll_to_element"),
  description: z.literal("Scroll to make a specific element visible in the viewport"),
  arguments: ElementSchema.merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const SetDeviceMetricsTool = z.object({
  name: z.literal("browser_set_device_metrics"),
  description: z.literal(
    "Override the attached tab's viewport size and mobile flag via CDP " +
    "(Emulation.setDeviceMetricsOverride). Useful for multi-breakpoint UI " +
    "audits without relaunching chromium — e.g. step through 390x844 / " +
    "768x1024 / 1280x800 in one session. Pass `reset:true` to clear the " +
    "override and restore the renderer's natural size. Width/height/mobile " +
    "are ignored when reset is true."
  ),
  arguments: z.object({
    width: z.number().int().min(1).optional().describe(
      "Viewport width in CSS pixels (1+). Required unless `reset: true`."
    ),
    height: z.number().int().min(1).optional().describe(
      "Viewport height in CSS pixels (1+). Required unless `reset: true`."
    ),
    deviceScaleFactor: z.number().min(0).default(1).describe(
      "Device pixel ratio (0 = use system default). Default: 1."
    ),
    mobile: z.boolean().default(false).describe(
      "Whether to emulate as a mobile device. Affects @media queries, " +
      "touch-event firing, viewport meta-tag handling. Default: false."
    ),
    reset: z.boolean().default(false).describe(
      "Clear any active device-metrics override (Emulation.clearDeviceMetricsOverride). " +
      "When true, width/height/deviceScaleFactor/mobile are ignored."
    ),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const SetFileInputTool = z.object({
  name: z.literal("browser_set_file_input"),
  description: z.literal(
    "Attach local file(s) to an <input type=file> via CDP DOM.setFileInputFiles — " +
    "the ONLY way to programmatically populate a file input (JS cannot set input.files " +
    "for security). Resolves the input by CSS selector, sets its files, and fires " +
    "'input'+'change' so the page/form reacts. CRITICAL: the paths must be ABSOLUTE and " +
    "exist ON THE BROWSER'S HOST filesystem — for isolated chromes that's the chromium-host " +
    "sidecar container, where the bind-mounted profiles dir is visible at " +
    "/app/.chrome-profiles/... (stage files there so the sidecar chrome can read them). " +
    "For a multi-file input pass several paths; for single-file inputs pass one. " +
    "Selector must match exactly one <input type=file>. " +
    "VERIFYING SUCCESS: do NOT rely on input.files afterward — React/controlled forms " +
    "consume the File into state and CLEAR input.files synchronously, so files.length==0 " +
    "is NORMAL and NOT a failure (the tool returns `count`=what was set, plus `landed`+a " +
    "`note` when the input was cleared); confirm via the form's own filename chip/UI. " +
    "SELECTORS on framework forms: the real <input type=file> is often hidden behind a " +
    "styled dropzone/button and keyed by `id` (which may contain dots/brackets) rather than " +
    "`name` — target the underlying input via input[id=\"...\"], not the visible button. " +
    "SLIPWAY PHONE (profile 'slipway-phone' or an isolated container 'slipway-phone-cN'): the " +
    "server reads each path from ITS OWN mounts (/mnt/nas/data/files/unibrowse-fetched = /app/fetched, " +
    "or the chrome-profiles dir) and sends the bytes; an http(s) URL in `paths` is fetched by the " +
    "phone itself. The phone opens the page's chooser with a real tap and answers it with those files " +
    "(no picker, no human needed); result names what the input then holds. " +
    "ARMED MODE (Slipway only) for an uploader with no reachable <input type=file> — e.g. inside a " +
    "CROSS-ORIGIN IFRAME (Google AdSense identity verification on payments.google.com), or one that " +
    "only creates its input when 'Browse files' is tapped: call with armOnly:true and paths (no " +
    "selector). The phone stores the files and answers the NEXT file chooser on THAT tab within " +
    "armTtlMs (default 60s, max 120s); then tap the page's upload button with browser_realistic_click " +
    "(x,y CSS px of the main page — the tap reaches into the iframe). That click's result says " +
    "'armed file chooser FIRED' or 'did NOT fire'. Check later with armStatus:true (no paths); drop an " +
    "unused slot with disarm:true. A chooser on any other tab is never given the files."
  ),
  arguments: z.object({
    selector: z.string().optional().describe(
      "CSS selector for the target <input type=file> (e.g. 'input[type=file]', " +
      "'#idFront', 'input[name=\"receipt\"]'). Must resolve to exactly one file input. " +
      "Required except in Slipway armed mode (armOnly / armStatus / disarm)."
    ),
    armOnly: z.boolean().optional().describe(
      "Slipway phone only: do not look for an input — arm `paths` for the next file chooser on this " +
      "tab (within armTtlMs), then open that chooser yourself with browser_realistic_click."
    ),
    armTtlMs: z.number().int().min(5000).max(120000).optional().describe(
      "Slipway armed mode: how long the armed files wait for a chooser. Default 60000, max 120000."
    ),
    armStatus: z.boolean().optional().describe(
      "Slipway phone only: report this tab's armed slot (armed / FIRED / expired, file count, accept " +
      "types). No paths needed."
    ),
    disarm: z.boolean().optional().describe(
      "Slipway phone only: drop this tab's armed slot if it has not fired, then report it. No paths needed."
    ),
    paths: z.array(z.string()).default([]).describe(
      "Absolute file path(s) on the BROWSER HOST (the chromium-host sidecar container for " +
      "isolated chromes), e.g. ['/app/.chrome-profiles/_uploads/foo/id-front.jpg']. Order preserved. " +
      "One path for a normal input; multiple for a `multiple` input. On the Slipway phone, a path " +
      "the mcp-server can read, or an http(s) URL. Required (at least one) except for armStatus/disarm."
    ),
  }).merge(TabTargetSchema).merge(ExtensionIdSchema).merge(MaxTokensSchema),
});

export const ListTabsTool = z.object({
  name: z.literal("browser_list_tabs"),
  description: z.literal("List all open Chrome browser tabs. NOTE: The tabIds returned here are Chrome tab IDs, only usable with browser_switch_tab and browser_close_tab. For targeting tabs in operations like browser_navigate/browser_snapshot, use browser_list_attached_tabs instead."),
  arguments: z.object({}).merge(ExtensionIdSchema).merge(MaxTokensSchema),
});

export const SwitchTabTool = z.object({
  name: z.literal("browser_switch_tab"),
  description: z.literal("Switch to a specific browser tab. Accepts either a numeric tabId or a tabTarget label (from browser_list_attached_tabs)."),
  arguments: z.object({
    tabId: z.number().optional().describe("Numeric Chrome tab ID to switch to"),
    tabTarget: z.union([z.string(), z.number()]).optional().describe("Tab label or ID (resolves via attached tab registry)"),
  }).merge(ExtensionIdSchema).merge(MaxTokensSchema).refine(d => d.tabId !== undefined || d.tabTarget !== undefined, {
    message: "Provide either tabId (number) or tabTarget (label/id)",
  }),
});

export const CreateTabTool = z.object({
  name: z.literal("browser_create_tab"),
  description: z.literal("Create a new browser tab and automatically attach it for control. Returns tabId and label that can be used as tabTarget in subsequent operations. NEW TABS OPEN IN THE BACKGROUND BY DEFAULT — the user's currently-focused tab stays focused so agent work doesn't disrupt user flow. Pass focus=true to override and bring the new tab to front. Use incognito=true for a fresh anonymous session (no cookies, history, or login state from the main profile). Requires 'Allow in incognito' to be enabled for unibrowse in chrome://extensions. When you pass `agent` the new tab is reserved to you so other agents can't drive it."),
  arguments: z.object({
    url: z.string().optional().describe("URL to open in the new tab (default: about:blank)"),
    incognito: z.boolean().optional().describe("Open tab in an incognito window for a fresh anonymous session. All incognito tabs share one persistent incognito window. Requires extension to be allowed in incognito (chrome://extensions)."),
    focus: z.boolean().optional().describe("Bring the new tab to front and focus it (default: false — opens in background so user flow isn't disrupted)."),
    agent: z.string().optional().describe("Your agent identifier; if supplied, the newly-created tab is reserved to you so other agents can't drive it without passing takeover:true."),
    takeover: z.boolean().optional().describe("Used together with agent: if the new tab's id collides with an existing reservation (rare), set true to forcibly take ownership."),
    shared: z.boolean().optional().describe("SLIPWAY PHONE ONLY. By default a tab created on the Slipway phone (profile 'slipway-phone') opens in its own ISOLATED container — a separate browser with a NEW extensionId and none of Ben's logins — and the response gives that extensionId to use for every later call. Pass shared:true ONLY when the flow needs Ben's own signed-in session on the phone (an OAuth Agree as him, a site he is already signed into). Close an isolated one with browser_finish_phone_solve({containerExtensionId, apply:false}). Ignored for every other browser."),
  }).merge(ExtensionIdSchema).merge(MaxTokensSchema),
});

// Full-session capture for server-to-server login transplant. Unlike get_cookies
// (one domain's cookies), this also returns the tab's localStorage/sessionStorage —
// where a modern SPA/OAuth/MSAL login keeps its real tokens, which no cookie carries.
export const CaptureSessionTool = z.object({
  name: z.literal("browser_capture_session"),
  description: z.literal(
    "Capture a full login session from a connected browser for a server-to-server transplant into a kept profile. Returns ALL cookies for the target tab's domain plus any extra domains named in `urls` (including HttpOnly, from the native cookie store) AND the tab's localStorage + sessionStorage — the token store a modern SPA/OAuth/MSAL login (e.g. the Azure portal) keeps auth in and which cookies cannot carry. Shape: {tabId, currentUrl, cookies, cookieCount, storage:{origin, local, session}}. ⛔ Returns credential VALUES for the transplant path only — never log or forward them."
  ),
  arguments: z.object({
    tabTarget: z.union([z.string(), z.number()]).optional().describe("Tab to capture (label or id). Defaults to the browser's selected tab."),
    urls: z.array(z.string()).optional().describe("Extra URLs/origins to also capture cookies for — a login often spans several (e.g. login.microsoftonline.com AND portal.azure.com). The target tab's own URL is always included."),
  }).merge(ExtensionIdSchema).merge(MaxTokensSchema),
});

export const CloseTabTool = z.object({
  name: z.literal("browser_close_tab"),
  description: z.literal("Close a specific browser tab. Accepts either a numeric tabId (from browser_list_tabs / browser_create_tab) or a tabTarget label (from browser_list_attached_tabs). Prefer tabTarget when you have a label."),
  arguments: z.object({
    tabId: z.number().optional().describe("Numeric Chrome tab ID to close"),
    tabTarget: z.union([z.string(), z.number()]).optional().describe("Tab label or ID (resolves via attached tab registry)"),
  }).merge(ExtensionIdSchema).merge(MaxTokensSchema).refine(d => d.tabId !== undefined || d.tabTarget !== undefined, {
    message: "Provide either tabId (number) or tabTarget (label/id)",
  }),
});

export const CreateWindowTool = z.object({
  name: z.literal("browser_create_window"),
  description: z.literal("Create a new browser window. Opens in the BACKGROUND by default — the user's currently-focused window stays in front so agent work doesn't disrupt user flow. Pass focused=true to bring the new window to front."),
  arguments: z.object({
    url: z.union([z.string(), z.array(z.string())]).optional().describe("URL or array of URLs to open in the new window (default: about:blank)"),
    focused: z.boolean().optional().describe("Whether the new window should be focused / brought to front (default: false — opens in background so user flow isn't disrupted)."),
    incognito: z.boolean().optional().describe("Whether to open in incognito/private mode (default: false)"),
    width: z.number().optional().describe("Window width in pixels"),
    height: z.number().optional().describe("Window height in pixels"),
    // Same gap as ReloadExtensionTool, found in the same pass: creating a
    // window is a per-BROWSER action and there was no way to say which
    // browser. The handler parses with zod, so an extensionId passed by a
    // caller was silently STRIPPED before routing ever saw it — the failure
    // looked like "it opened somewhere else" rather than like a rejected
    // argument.
  }).merge(ExtensionIdSchema).merge(MaxTokensSchema),
});

export const FillFormTool = z.object({
  name: z.literal("browser_fill_form"),
  description: z.literal("Fill multiple form fields at once, including forms inside iframes via frameTarget."),
  arguments: z.object({
    fields: z.array(
      z.object({
        element: z
          .string()
          .describe("Human-readable field description"),
        ref: z
          .string()
          .describe("Exact field reference from the page snapshot"),
        value: z
          .string()
          .describe("Value to fill in the field"),
      })
    ).describe("Array of fields to fill"),
  }).merge(TabTargetSchema).merge(FrameTargetSchema).merge(MaxTokensSchema),
});

export const SubmitFormTool = z.object({
  name: z.literal("browser_submit_form"),
  description: z.literal("Submit a form"),
  arguments: ElementSchema.merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const GetNetworkLogsTool = z.object({
  name: z.literal("browser_get_network_logs"),
  description: z.literal("Get captured network requests/responses. Pass tabTarget to scope to a single tab (avoids cross-tab leakage that used to happen because the log was global). Pass since=<epoch ms> to skip stale entries from earlier in the session. The underlying buffer is capped at 1000 entries (rolling) so a long-lived session can't accumulate megabytes of stale traffic."),
  arguments: z.object({
    filter: z.string().optional().describe("Optional filter to match URLs (e.g., 'api', '.json')"),
    since: z.number().int().nonnegative().optional().describe("Only return entries with timestamp >= this epoch-ms value. Useful to skip stale entries from prior navigations."),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const SnapshotTool = z.object({
  name: z.literal("browser_snapshot"),
  description: z.literal(
    "Capture accessibility snapshot of the current page or a specific iframe. " +
    "Use this for getting references to elements to interact with. " +
    "Defaults to interactive elements only (buttons, links, inputs, etc.) to minimize context usage. " +
    "Set interactiveOnly: false for the full tree. " +
    "Use frameTarget to snapshot the contents of a specific iframe."
  ),
  arguments: z.object({
    interactiveOnly: z.boolean().default(true).describe("Only include interactive elements (buttons, links, inputs, etc.). Default: true. Set to false for the full accessibility tree."),
    maxDepth: z.number().default(5).describe("Maximum depth to traverse in the accessibility tree. Default: 5."),
  }).merge(TabTargetSchema).merge(FrameTargetSchema).merge(MaxTokensSchema),
});

export const ClickTool = z.object({
  name: z.literal("browser_click"),
  description: z.literal("Perform click on a web page element, including elements inside iframes via frameTarget."),
  arguments: ElementSchema.merge(TabTargetSchema).merge(FrameTargetSchema).merge(MaxTokensSchema),
});

export const DragTool = z.object({
  name: z.literal("browser_drag"),
  description: z.literal("Perform drag and drop between two elements"),
  arguments: z.object({
    startElement: z
      .string()
      .describe(
        "Human-readable source element description used to obtain the permission to interact with the element"
      ),
    startRef: z
      .string()
      .describe("Exact source element reference from the page snapshot"),
    endElement: z
      .string()
      .describe(
        "Human-readable target element description used to obtain the permission to interact with the element"
      ),
    endRef: z
      .string()
      .describe("Exact target element reference from the page snapshot"),
  }).merge(TabTargetSchema).merge(FrameTargetSchema).merge(MaxTokensSchema),
});

export const HoverTool = z.object({
  name: z.literal("browser_hover"),
  description: z.literal("Hover over element on page, including elements inside iframes via frameTarget."),
  arguments: ElementSchema.merge(TabTargetSchema).merge(FrameTargetSchema).merge(MaxTokensSchema),
});

export const TypeTool = z.object({
  name: z.literal("browser_type"),
  description: z.literal("Type text into editable element, including inputs inside iframes via frameTarget."),
  arguments: ElementSchema.extend({
    text: z.string().describe("Text to type into the element"),
    submit: z
      .boolean()
      .describe("Whether to submit entered text (press Enter after)"),
  }).merge(TabTargetSchema).merge(FrameTargetSchema).merge(MaxTokensSchema),
});

export const SelectOptionTool = z.object({
  name: z.literal("browser_select_option"),
  description: z.literal("Select an option in a dropdown"),
  arguments: ElementSchema.extend({
    values: z
      .array(z.string())
      .describe(
        "Array of values to select in the dropdown. This can be a single value or multiple values."
      ),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const ScreenshotTool = z.object({
  name: z.literal("browser_screenshot"),
  description: z.literal(
    "Take a screenshot of the current page, returned inline as base64. " +
    "⚠️ A full desktop page commonly exceeds the response limit and comes back TRUNCATED " +
    "with no image (measured 2026-11-27: Merchant Center page, ~162K tokens). There is no " +
    "save-to-file argument here, and an unknown one such as saveTo is silently dropped. " +
    "⭐ To keep or look at a capture, use browser_segmented_screenshot with an element " +
    "selector (e.g. '[role=main]') and outputDir /app/fetched/<yours>, then Read the PNG."
  ),
  arguments: TabTargetSchema.merge(MaxTokensSchema),
});

export const SegmentedScreenshotTool = z.object({
  name: z.literal("browser_segmented_screenshot"),
  description: z.literal(
    "Capture multiple screenshots of specific page elements based on CSS selectors. " +
    "Each selector will produce a separate PNG image file saved to disk. " +
    "Elements are automatically scrolled into view before capture. " +
    "Returns array of file paths (not base64) to minimize context usage. " +
    "⭐ PREFER THIS OVER browser_screenshot for anything you intend to look at: that one " +
    "returns base64 through the response at a measured 0.955 tokens per source byte, so a " +
    "52KB PNG costs ~49,600 tokens. Capture here, then Read the file — Read renders a PNG " +
    "visually at no such cost. " +
    "⛔ PASS outputDir EXPLICITLY, under /app/fetched/<yours>, which is bind-mounted to " +
    "/mnt/nas/data/files/unibrowse-fetched and readable from every host. " +
    "⚠️ The container writes as root, so clean up with " +
    "`docker exec unibrowse-mcp-server rm -rf /app/fetched/<yours>`, not rm."
  ),
  arguments: z.object({
    selectors: z
      .array(z.string())
      .min(1)
      .describe(
        "Array of CSS selectors identifying elements to capture " +
        "(e.g., ['.header', '.main', '.footer']). " +
        "Each element will be captured as a separate image."
      ),
    outputDir: z
      .string()
      .optional()
      .describe(
        "Output directory. ⛔ EFFECTIVELY REQUIRED — give it /app/fetched/<yours>. " +
        "The server defaults to UNIBROWSE_SCREENSHOT_DIR (set to /app/fetched in " +
        "docker-compose) and falls back to /tmp only for a non-container deployment. " +
        "A bare /tmp inside the container has NO bind mount, so the PNG lands where " +
        "the caller cannot open it and nothing errors. The response tells you which " +
        "case you got: pathsAre 'host-visible' (with hostPaths) or 'container-local'."
      ),
    prefix: z
      .string()
      .optional()
      .describe("Filename prefix (default: 'segment')"),
    includeLabels: z
      .boolean()
      .optional()
      .describe(
        "Include element ID or first class name in filename " +
        "(default: false)"
      ),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const GetConsoleLogsTool = z.object({
  name: z.literal("browser_get_console_logs"),
  description: z.literal(
    "Get console logs from the browser. Entries are tagged source:\"page\" (from a tab) or " +
    "source:\"background\" (the extension's own service worker — its errors and handler failures). " +
    "Pass source:\"background\" to get ONLY extension errors: an unfiltered call on a busy browser " +
    "can exceed 200k characters of page noise and bury them."
  ),
  arguments: z.object({
    source: z.enum(["page", "background", "all"]).optional()
      .describe("Filter by origin: 'background' = the extension's own service worker only, 'page' = tabs only, 'all' = both (default)."),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const EvaluateTool = z.object({
  name: z.literal("browser_evaluate"),
  description: z.literal(
    "Evaluate JavaScript expression in the page or inside a specific iframe. " +
    "Use frameTarget with a frameId from browser_list_frames to execute inside a SAME-ORIGIN iframe. " +
    "⛔ Cross-origin iframes cannot be reached: they are out-of-process and browser_list_frames " +
    "does not enumerate them, so no usable frameId exists (measured 2026-09-11). " +
    "⭐ IF fetch() INSIDE AN EVALUATE THROWS \"Failed to fetch\" ON A BOT-PROTECTED SITE (Radware, " +
    "Akamai, Cloudflare), THE REQUEST IS NOT MALFORMED — YOU ARE DETECTED. This extension replaces " +
    "window.fetch and window.XMLHttpRequest to record network activity, so window.fetch.toString() " +
    "does not report [native code] and the protection layer can see the wrap and refuse. " +
    "⇒ WORKAROUND, measured 2026-10-02 on eBay sold-comp pages (3.5MB of HTML where window.fetch threw): " +
    "run the request from a fresh same-origin iframe, a realm this extension has not instrumented — " +
    "const f=document.createElement('iframe'); f.style.display='none'; document.body.appendChild(f); " +
    "const r=await f.contentWindow.fetch(url,{credentials:'include'}); const html=await r.text(); f.remove(); " +
    "Cookies and session carry, because it is same-origin. " +
    "⚠️ A stack trace naming network-interceptor.js is NOT evidence the interceptor corrupted your call: " +
    "the line it names is where it awaits the REAL fetch, so a throw there means the underlying request " +
    "was rejected. " +
    "⚠️ Same cause, no workaround — attaching the debugger is itself detectable, so some sites serve a bot " +
    "challenge on attach rather than on navigation."
  ),
  arguments: z.object({
    expression: z
      .string()
      .describe("JavaScript expression to evaluate in page context"),
  }).merge(TabTargetSchema).merge(FrameTargetSchema).merge(MaxTokensSchema),
});

export const ListFramesTool = z.object({
  name: z.literal("browser_list_frames"),
  description: z.literal(
    "List all frames (iframes) in the current page. " +
    "Returns frameId, url, parentFrameId, name, and best-effort iframeSelector for each frame. " +
    "Use the frameId with browser_evaluate, browser_click, browser_type, browser_snapshot, " +
    "browser_query_dom, and browser_fill_form via their frameTarget parameter to operate inside a frame. " +
    "⛔ LISTS SAME-ORIGIN FRAMES ONLY. Cross-origin iframes are out-of-process under Chrome's " +
    "site isolation and are owned by a separate CDP target; this tool reads only the tab's own " +
    "target, so they are absent from the result. An absent frame is NOT evidence the page lacks " +
    "it, nor that the site refused framing. MEASURED 2026-09-11: two iframes injected in one call, " +
    "same-origin listed, cross-origin absent, both present in the DOM and rendered."
  ),
  arguments: TabTargetSchema.merge(MaxTokensSchema),
});

export const GetErrorsTool = z.object({
  name: z.literal("browser_get_errors"),
  description: z.literal(
    "Get a unified error report across all attached browser tabs and the extension background. " +
    "Returns page-level errors/warnings (from all tabs), background handler errors, tab health status, " +
    "and a summary. Use 'since' to filter to errors after a timestamp. " +
    "Designed for the heal/diagnostic workflow — call this first when something seems wrong."
  ),
  // ⚠️ MUST merge TabTargetSchema — that is what carries extensionId/tabTarget.
  // Without it, zod's .parse() STRIPS the extensionId the caller passed, the
  // router's payload fallback finds nothing, and the call dies telling the
  // caller to pass the field they just passed. Measured live 2026-08-13 with
  // three browsers connected. Worst possible tool to lose: its own description
  // says "call this first when something seems wrong", so the one tool built
  // for diagnosis was the one that failed in the multi-browser setup that is
  // now normal.
  arguments: z.object({
    since: z.number().optional().describe("Only return errors after this Unix ms timestamp"),
    levelsOnly: z.array(z.string()).optional().describe("Filter page errors to these levels (e.g. ['error']). Defaults to error+warning."),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const ReloadExtensionTool = z.object({
  name: z.literal("browser_reload_extension"),
  // ⛔ THE OLD DESCRIPTION PROMISED "reconnects automatically within ~2
  // seconds". That is FALSE, and it is the sentence that caused the damage:
  // it is why this tool was fired at ben's primary desktop Chrome on
  // 2026-08-31 (3+ minutes dead, every attached tab lost) and it would have
  // been fired at it again on 2026-09-01. A tool description IS the safety
  // interlock for a tool that has no other one.
  //
  // MEASURED 2026-09-01 on `unibrowse-reload-probe`, a throwaway sidecar
  // chromium launched for the purpose: socket closed 1001 on reload, and 70s
  // later — two full sw-keepalive periods — it had NOT reconnected. Read the
  // extension's own heartbeat ring out of chrome.storage.local on disk
  // afterwards: ZERO records for the whole window, so the service worker never
  // started even once. That is the discriminator; everything before this was
  // inference.
  //
  // ⭐ THE MECHANISM, so nobody re-derives it: chrome.runtime.reload() tears
  // the extension down, which CLEARS the `sw-keepalive` alarm. That alarm is
  // the only thing that can wake a dormant MV3 service worker, and Chrome
  // starts a worker only to deliver it an event. No alarm, no event, no
  // worker, no reconnect — by construction, not by bug.
  //
  // ⚠️ Scope: NOT container-only, NOT desktop-only. Measured on both. It is a
  // property of the tool, not of the target.
  description: z.literal(
    "⛔ DANGEROUS — READ BEFORE CALLING. Calls chrome.runtime.reload(), which " +
    "LEAVES THE BROWSER PERMANENTLY DISCONNECTED from unibrowse and DROPS EVERY " +
    "ATTACHED TAB. It does NOT reconnect on its own, on any browser kind: the " +
    "reload clears the sw-keepalive alarm, and that alarm is the only thing that " +
    "can wake an MV3 service worker, so nothing inside the extension can revive " +
    "it (measured 2026-08-31 on desktop Chrome, again 2026-09-01 on a sidecar " +
    "chromium — 70s and zero service-worker starts). " +
    "⛔ NEVER call this on a browser someone is using. " +
    "USE INSTEAD: for a server-launched chromium, browser_launch_isolated_chrome" +
    "({profileName, freshProfile:false}) — a process-only relaunch that also picks " +
    "up current extension code; for a desktop browser, the ↻ Reload control on the " +
    "unibrowse card at chrome://extensions, or scripts/unibrowse-extension-reload.mjs " +
    "over CDP where --remote-debugging-port is open. " +
    "Pass extensionId to choose WHICH browser when several are connected."
  ),
  // ⚠️ This took no target at all until 2026-08-14, while GetErrorsTool
  // directly above it had been given one. Same file, same domain, same
  // handler module — fixed on one, never propagated to its sibling.
  //
  // The consequence was worse here than a missing filter: with several
  // browsers connected there was NO WAY to say which one to reload, so the
  // only honest options were to refuse or to guess. On this fleet a guess can
  // land on another person's browser or on the container serving other agents' tabs,
  // which is why the tool sat unused and Ben kept being asked to reload by
  // hand — twice asking why I wasn't doing it myself.
  //
  // ExtensionIdSchema rather than TabTargetSchema: reloading is a per-BROWSER
  // action, not a per-tab one, so tabTarget/agent/takeover would be noise.
  arguments: z.object({}).merge(ExtensionIdSchema).merge(MaxTokensSchema),
});

// DOM Exploration Tools

export const QueryDOMTool = z.object({
  name: z.literal("browser_query_dom"),
  description: z.literal(
    "Query DOM elements by CSS selector and return basic info without full ARIA tree. " +
    "Use frameTarget to query inside a specific iframe."
  ),
  arguments: z.object({
    selector: z.string().describe("CSS selector to query elements"),
    limit: z
      .number()
      .optional()
      .describe("Maximum number of elements to return (default: 10)"),
  }).merge(TabTargetSchema).merge(FrameTargetSchema).merge(MaxTokensSchema),
});

export const GetVisibleTextTool = z.object({
  name: z.literal("browser_get_visible_text"),
  description: z.literal(
    "Get visible text content from the page or a specific element"
  ),
  arguments: z.object({
    selector: z
      .string()
      .optional()
      .describe("Optional CSS selector to get text from specific element"),
    maxLength: z
      .number()
      .optional()
      .describe("Maximum text length to return (default: 5000)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const GetComputedStylesTool = z.object({
  name: z.literal("browser_get_computed_styles"),
  description: z.literal("Get computed CSS styles for an element"),
  arguments: z.object({
    selector: z.string().describe("CSS selector for the target element"),
    properties: z
      .array(z.string())
      .optional()
      .describe(
        "Specific CSS properties to retrieve (e.g. ['display', 'color']). If not specified, returns common layout properties."
      ),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const CheckVisibilityTool = z.object({
  name: z.literal("browser_check_visibility"),
  description: z.literal(
    "Check if element is visible, hidden, in viewport, or has specific display state"
  ),
  arguments: z.object({
    selector: z.string().describe("CSS selector for the target element"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const GetAttributesTool = z.object({
  name: z.literal("browser_get_attributes"),
  description: z.literal("Get all attributes or specific attributes of an element"),
  arguments: z.object({
    selector: z.string().describe("CSS selector for the target element"),
    attributes: z
      .array(z.string())
      .optional()
      .describe(
        "Specific attributes to retrieve (e.g. ['href', 'class']). If not specified, returns all attributes."
      ),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const CountElementsTool = z.object({
  name: z.literal("browser_count_elements"),
  description: z.literal("Count number of elements matching a CSS selector"),
  arguments: z.object({
    selector: z.string().describe("CSS selector to count matching elements"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const GetPageMetadataTool = z.object({
  name: z.literal("browser_get_page_metadata"),
  description: z.literal(
    "Get page metadata including title, description, Open Graph tags, schema.org data, etc."
  ),
  arguments: TabTargetSchema.merge(MaxTokensSchema),
});

export const GetFilteredAriaTreeTool = z.object({
  name: z.literal("browser_get_filtered_aria_tree"),
  description: z.literal(
    "Get ARIA tree with filters to reduce token usage (e.g. only interactive elements, specific roles, max depth). " +
    "Use frameTarget to get the ARIA tree of a specific iframe."
  ),
  arguments: z.object({
    roles: z
      .array(z.string())
      .optional()
      .describe(
        "Filter to only include elements with these ARIA roles (e.g. ['button', 'link', 'textbox'])"
      ),
    maxDepth: z
      .number()
      .optional()
      .describe("Maximum depth to traverse in the tree (default: 5)"),
    interactiveOnly: z
      .boolean()
      .optional()
      .describe("Only include interactive elements (buttons, links, inputs, etc.)"),
  }).merge(TabTargetSchema).merge(FrameTargetSchema).merge(MaxTokensSchema),
});

export const FindByTextTool = z.object({
  name: z.literal("browser_find_by_text"),
  description: z.literal(
    "Find elements containing specific text (case-insensitive, partial match)"
  ),
  arguments: z.object({
    text: z.string().describe("Text to search for in elements"),
    selector: z
      .string()
      .optional()
      .describe("Optional CSS selector to narrow search scope"),
    exact: z
      .boolean()
      .optional()
      .describe("Whether to match exact text (default: false for partial match)"),
    limit: z
      .number()
      .optional()
      .describe("Maximum number of results to return (default: 10)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const GetFormValuesTool = z.object({
  name: z.literal("browser_get_form_values"),
  description: z.literal(
    "Get current values of all form fields in a form or the entire page"
  ),
  arguments: z.object({
    formSelector: z
      .string()
      .optional()
      .describe("Optional CSS selector for a specific form. If not specified, gets all form fields on the page."),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const CheckElementStateTool = z.object({
  name: z.literal("browser_check_element_state"),
  description: z.literal(
    "Check element state: enabled/disabled, checked/unchecked, selected, readonly, required, etc."
  ),
  arguments: z.object({
    selector: z.string().describe("CSS selector for the target element"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const RequestUserActionTool = z.object({
  name: z.literal("browser_request_user_action"),
  description: z.literal(
    "Request the user to perform an action in the browser. Shows a notification and overlay with instructions. User can complete or reject the request. Captures all interactions from request to completion via the background log. More flexible than request_demonstration - use this for both learning workflows AND getting user assistance."
  ),
  arguments: z.object({
    request: z.string().describe("Clear instructions for what you want the user to do (e.g., 'Please navigate to your shopping cart and add an item')"),
    timeout: z.number().optional().describe("Maximum time to wait for user response in seconds (default: 300s = 5 minutes). After timeout, request is automatically cancelled."),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// Background Interaction Log Tools

export const GetInteractionsTool = z.object({
  name: z.literal("browser_get_interactions"),
  description: z.literal(
    "Retrieve user interactions from the background audit log. Interactions are continuously recorded in the background while connected to a tab. Query any time segment with flexible filtering."
  ),
  arguments: z.object({
    startTime: z
      .number()
      .optional()
      .describe("Start time as Unix timestamp in ms, or negative offset from now (e.g., -60000 = last minute)"),
    endTime: z
      .number()
      .optional()
      .describe("End time as Unix timestamp in ms, or negative offset from now"),
    limit: z
      .number()
      .optional()
      .describe("Maximum number of interactions to return (default: 50)"),
    offset: z
      .number()
      .optional()
      .describe("Skip first N interactions for pagination (default: 0)"),
    types: z
      .array(z.string())
      .optional()
      .describe("Filter by interaction types (e.g., ['click', 'keyboard', 'scroll', 'navigation'])"),
    urlPattern: z
      .string()
      .optional()
      .describe("Filter by URL regex pattern"),
    selectorPattern: z
      .string()
      .optional()
      .describe("Filter by CSS selector regex pattern"),
    sortOrder: z
      .enum(["asc", "desc"])
      .optional()
      .describe("Sort order by timestamp (default: desc - newest first)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const PruneInteractionsTool = z.object({
  name: z.literal("browser_prune_interactions"),
  description: z.literal(
    "Remove interactions from the background audit log based on various criteria. Allows selective pruning by time, count, type, or pattern."
  ),
  arguments: z.object({
    before: z
      .number()
      .optional()
      .describe("Remove all interactions before this Unix timestamp in ms"),
    after: z
      .number()
      .optional()
      .describe("Remove all interactions after this Unix timestamp in ms"),
    between: z
      .tuple([z.number(), z.number()])
      .optional()
      .describe("Remove interactions within time range [startTime, endTime] in ms"),
    keepLast: z
      .number()
      .optional()
      .describe("Keep only the last N interactions, remove all older ones"),
    keepFirst: z
      .number()
      .optional()
      .describe("Keep only the first N interactions, remove all newer ones"),
    removeOldest: z
      .number()
      .optional()
      .describe("Remove the oldest N interactions"),
    types: z
      .array(z.string())
      .optional()
      .describe("Remove only these interaction types"),
    excludeTypes: z
      .array(z.string())
      .optional()
      .describe("Remove all interactions except these types"),
    urlPattern: z
      .string()
      .optional()
      .describe("Remove interactions matching this URL regex"),
    selectorPattern: z
      .string()
      .optional()
      .describe("Remove interactions matching this selector regex"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const SearchInteractionsTool = z.object({
  name: z.literal("browser_search_interactions"),
  description: z.literal(
    "Search the background interaction log using text queries. Searches across selectors, values, URLs, and element text content."
  ),
  arguments: z.object({
    query: z
      .string()
      .describe("Text to search for in interactions (searches selectors, values, URLs, element text)"),
    types: z
      .array(z.string())
      .optional()
      .describe("Filter by interaction types"),
    startTime: z
      .number()
      .optional()
      .describe("Start time filter (Unix timestamp in ms or negative offset)"),
    endTime: z
      .number()
      .optional()
      .describe("End time filter (Unix timestamp in ms or negative offset)"),
    limit: z
      .number()
      .optional()
      .describe("Maximum number of results (default: 50)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// Cookie Management Tools
export const GetCookiesTool = z.object({
  name: z.literal("browser_get_cookies"),
  description: z.literal(
    "Get cookies for a specific URL or all cookies. ⛔ PASS tabTarget WHEN THE TAB IS INCOGNITO " +
    "or in a launched profile: Chrome keeps a separate cookie store per incognito session, and " +
    "without tabTarget this reads the DEFAULT profile's store — returning a different account's " +
    "session than the tab you are looking at. Returns the storeId it actually read."
  ),
  arguments: z.object({
    url: z
      .string()
      .optional()
      .describe("URL to get cookies for (if not provided, gets all cookies)"),
    name: z
      .string()
      .optional()
      .describe("Filter by cookie name"),
    domain: z
      .string()
      .optional()
      .describe("Filter by cookie domain"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const SetCookieTool = z.object({
  name: z.literal("browser_set_cookie"),
  description: z.literal(
    "Set a cookie for a specific URL. ⛔ PASS tabTarget for an incognito or launched-profile tab — " +
    "without it the cookie is written to the DEFAULT profile's store, not the tab's."
  ),
  arguments: z.object({
    url: z.string().describe("URL to set the cookie for"),
    name: z.string().describe("Cookie name"),
    value: z.string().describe("Cookie value"),
    domain: z.string().optional().describe("Cookie domain"),
    path: z.string().optional().describe("Cookie path (default: /)"),
    secure: z.boolean().optional().describe("Secure flag (default: false)"),
    httpOnly: z.boolean().optional().describe("HttpOnly flag (default: false)"),
    sameSite: z
      .enum(["no_restriction", "lax", "strict"])
      .optional()
      .describe("SameSite attribute"),
    expirationDate: z
      .number()
      .optional()
      .describe("Expiration date in Unix timestamp (seconds since epoch)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const DeleteCookieTool = z.object({
  name: z.literal("browser_delete_cookie"),
  description: z.literal(
    "Delete a specific cookie. ⛔ PASS tabTarget for an incognito or launched-profile tab — without " +
    "it this deletes from the DEFAULT profile's store."
  ),
  arguments: z.object({
    url: z.string().describe("URL of the cookie to delete"),
    name: z.string().describe("Name of the cookie to delete"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const ClearCookiesTool = z.object({
  name: z.literal("browser_clear_cookies"),
  description: z.literal(
    "Clear cookies, optionally filtered by URL or domain. ⛔ DESTRUCTIVE AND PROFILE-SCOPED: pass " +
    "tabTarget for an incognito or launched-profile tab. ⛔ SINCE 2026-10-02 a call with NO tabTarget " +
    "is REFUSED unless you also pass includeDefaultProfile:true — without a tab this clears the " +
    "operator's REAL browsing session (his eBay/Amazon/banking logins), and it used to do that while " +
    "returning a cheerful \"Cleared N cookie(s)\"."
  ),
  arguments: z.object({
    url: z
      .string()
      .optional()
      .describe("Only clear cookies for this URL"),
    domain: z
      .string()
      .optional()
      .describe("Only clear cookies for this domain"),
    includeDefaultProfile: z
      .boolean()
      .optional()
      .describe(
        "Required to clear cookies from the DEFAULT profile, i.e. when no tabTarget is given. " +
        "⛔ This is the operator's own browsing session — setting it true logs him out of whatever " +
        "you match. There is no narrower filter that makes it safe: 'clear ebay.com from the default " +
        "profile' IS the damaging call. Omitting a tabTarget by accident now errors instead of " +
        "deleting; this flag exists so the destructive case has to be stated out loud."
      ),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// Download Management Tools
export const DownloadFileTool = z.object({
  name: z.literal("browser_download_file"),
  description: z.literal("Download a file from a URL"),
  arguments: z.object({
    url: z.string().describe("URL of the file to download"),
    filename: z
      .string()
      .optional()
      .describe("Suggested filename for the download"),
    saveAs: z
      .boolean()
      .optional()
      .describe("Whether to prompt user for save location (default: false)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const GetDownloadsTool = z.object({
  name: z.literal("browser_get_downloads"),
  description: z.literal("Get list of downloads with optional filtering"),
  arguments: z.object({
    query: z
      .array(z.string())
      .optional()
      .describe("Search query terms to filter downloads"),
    orderBy: z
      .array(z.enum(["startTime", "endTime", "url", "filename", "bytesReceived"]))
      .optional()
      .describe("Fields to order results by"),
    limit: z
      .number()
      .optional()
      .describe("Maximum number of downloads to return"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const CancelDownloadTool = z.object({
  name: z.literal("browser_cancel_download"),
  description: z.literal("Cancel a download in progress"),
  arguments: z.object({
    downloadId: z.number().describe("ID of the download to cancel"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const OpenDownloadTool = z.object({
  name: z.literal("browser_open_download"),
  description: z.literal("Open a downloaded file"),
  arguments: z.object({
    downloadId: z.number().describe("ID of the download to open"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// ⛔ WHY THIS EXISTS, AND WHY THE OBVIOUS ALTERNATIVES DO NOT WORK.
//
// Getting an authenticated file OFF a browser we drive had no supported path.
// The three things a caller reaches for first all fail:
//
//   1. browser_download_file — lands the file on the BROWSER's machine. For a
//      remote browser (a laptop over the proxy) the requesting agent has no
//      shell there, so the bytes are somewhere it cannot read. get_downloads
//      returns metadata only; open_download opens it on that machine.
//   2. base64 back through browser_evaluate — arithmetically dead, not merely
//      wasteful. MEASURED 2026-09-12 with the server's own js-tiktoken encoder:
//      base64 of binary costs 0.955 TOKENS PER SOURCE BYTE (1.40 chars/token,
//      stable 64KB→500KB). The 25,000-token response cap therefore carries
//      ~26KB of file. One 500KB PDF is ~478,000 tokens. Raising
//      MAX_MCP_OUTPUT_TOKENS does not rescue it, it only moves the cliff.
//   3. an in-PAGE fetch that POSTs to us — blocked by the page's own
//      connect-src CSP on exactly the sites that matter (SharePoint, Workday).
//      ⚠️ That failure surfaces as a network error, not a policy one, so it
//      reads like our server being down.
//
// So the fetch happens in the SERVICE WORKER, which carries the browser's
// cookies and is not bound by any page's CSP, and the bytes go straight to the
// server over HTTP — the same out-of-band path _uploadRecordingSnapshot has
// used for recordings since c2fbd13. Nothing touches a tool response.
export const FetchToServerTool = z.object({
  name: z.literal("browser_fetch_to_server"),
  description: z.literal(
    "Fetch a URL using the browser's own logged-in session and store the bytes on the unibrowse server. " +
    "Use this for any file behind a login — SSO-gated PDFs, exports, attachments — that a plain curl cannot reach. " +
    "The file never passes through the tool response, so size is limited by the server (100MB), not by the token cap. " +
    "Returns metadata only: id, path on the server, byte count, content type and sha256. " +
    "⭐ Files land under /mnt/nas/data/files, which is the fleet NAS — so ANY seat on ANY host can read the returned path directly, with no ssh and no copy step. " +
    "⚠️ The same fact is the exposure: every agent seat in the fleet can read whatever you put there. " +
    "⛔ Personal records — pay statements, benefits, anything identifying a person — need the operator to say so explicitly AND to say where they land. Do not infer it from the task. " +
    "⚠️ Asked on 2026-09-12 Ben first said policy/resource documents only, then widened it to include pay statements 13 minutes later. Treat any scope written down here as possibly stale and confirm it, rather than citing this sentence as authority."
  ),
  arguments: z.object({
    url: z.string().describe("URL to fetch. Resolved and fetched BY THE BROWSER, so it may be a login-gated URL that is unreachable from the server."),
    filename: z
      .string()
      .optional()
      .describe("Suggested filename. Sanitised server-side to a bare basename; the stored name is always prefixed with the generated id, so this cannot collide or escape the directory. ⚠️ PREFER OMITTING IT: your extension overrides what the server actually received, so guessing '.pdf' from a URL like sys_attachment.do stores a Word document under a .pdf name and nothing flags it. Left unset, the name comes from Content-Disposition or the URL path. Read the returned contentType for what the file actually is."),
    label: z
      .string()
      .optional()
      .describe("Free-text note stored alongside the file — e.g. which agent asked for it and why. Shows up in browser_list_fetched. Any characters are fine, including en-dashes and accents: the server percent-encodes this before it reaches the browser and decodes it on the way back."),
    allowHtml: z
      .boolean()
      .optional()
      .describe("Store the response even when it is text/html. Default false: an HTML body is refused, because a login wall answers 200 with HTML and storing that as a PDF looks like success on every axis the caller can see. Set this only when you have established the target genuinely IS an HTML document — the error text tells you how to tell the two apart. ⚠️ Enforced in the extension, so it needs that browser's extension reloaded (↻) to take effect; on a browser still running older code the HTML is refused regardless of this flag."),
    destination: z
      .string()
      .optional()
      .describe("Subdirectory of the fetched store to land this file in, e.g. 'laura-work/benefits'. RELATIVE only (letters, digits, dot, underscore, hyphen; max 4 levels) — absolute paths are refused. EVERY segment of a nested path is created 0700 and owned by the store's owner — not merely the last one — so the bytes land private on the FIRST write instead of sitting in the shared directory until you move them, and so a nested path is as readable to you as a flat one. ⛔ This does NOT make the file private from other agent seats and nothing can: every seat on every host runs as the same uid (measured 2026-09-13), so any seat that can read the store can read your subdirectory. What it does buy is that the file is never world-readable even momentarily, and that a non-agent account on the NAS cannot read it."),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// ── Remote captcha solving ───────────────────────────────────────────────────
//
// ⛔ browser_request_user_action is NOT this, and reaching for it is the mistake
// these exist to prevent: it draws an overlay IN THE BROWSER and waits for
// someone sitting at it. Every browser this fleet drives is somewhere the
// operator is not — a headless sidecar, a laptop across a VPN — so that overlay
// is shown to an empty room and the agent blocks until timeout.
//
// These are ASYNCHRONOUS on purpose. A captcha takes as long as it takes a human
// to notice a phone buzz, and an MCP call that blocks for minutes is a call that
// times out. Request returns a session id immediately; poll it.
export const RequestCaptchaSolveTool = z.object({
  name: z.literal("browser_request_captcha_solve"),
  description: z.literal(
    "⛔ RETIRED AS A LINK (Ben 2026-11-11): this now routes to Slipway — it calls browser_solve_on_phone with your extensionId, tabTarget, prompt and agent, and returns that tool's result; wait for the [slipway-solved] DM, then call browser_finish_phone_solve. Pass extensionId (required). The old tap-relay link below is minted only with legacyLink:true, for an explicit request. " +
    "LEGACY: Hand a captcha to a human's phone and get a session id back immediately. " +
    "Serves a phone-sized page showing a live screenshot of the tab; the human taps it, and taps replay as REAL clicks (CDP Input) in that tab. " +
    "Publishes the page as an ATC artifact so it is reachable off-LAN with no VPN, and sends the link to the solver. " +
    "⭐ PASS `agent`: the notice is then sent AS you, so it appears in YOUR channel or thread rather than in a bare DM, and you are DMed the moment the human solves it — without `agent` nobody is told about the solve. " +
    "Poll browser_check_captcha_solve for the outcome; do not busy-wait on this call. " +
    "⚠️ The returned URL lets its holder click inside a live logged-in browser — it is bound to ONE tab, expires (default 10 min), and is single-use, but treat it like any other credential. " +
    "⚠️ This does not defeat captchas that score the SESSION rather than the answer (mouse paths, timing, IP reputation). It solves 'a human needs to look at this'."
  ),
  arguments: z.object({
    prompt: z
      .string()
      .optional()
      .describe("What to tell the human, e.g. 'Pick all the traffic lights on the Experian opt-out form'. Shown as the page heading. Say which site and why, or they are being asked to click an anonymous grid."),
    ttlSeconds: z
      .number()
      .optional()
      .describe("How long the link stays live (default 600, min 30, max 3600). After this the session refuses everything."),
    notify: z
      .string()
      .optional()
      .describe("ATC subscriber to send the link to (default: the operator). Set this when someone other than the operator should solve it."),
    rect: z
      .object({
        x: z.number(), y: z.number(), width: z.number(), height: z.number(),
      })
      .optional()
      .describe("Optional viewport-CSS-pixel box outside which taps are REFUSED, narrowing what a leaked link can touch. ⚠️ Usually leave unset: reCAPTCHA's tile challenge opens OUTSIDE the checkbox's box, so clamping to the widget you can see makes the puzzle unreachable."),
    legacyLink: z.boolean().optional().describe("Mint the RETIRED tap-relay link instead of routing to Slipway. Only when someone explicitly asks for the link."),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const CheckCaptchaSolveTool = z.object({
  name: z.literal("browser_check_captcha_solve"),
  description: z.literal(
    "Poll a captcha session opened by browser_request_captcha_solve. Returns state (pending | solved | expired | cancelled), how many taps and text entries were sent, seconds remaining, and any note the solver left. " +
    "⭐ 'solved' means the HUMAN pressed Done — it is their assertion that the captcha is dealt with, not a verification that the page accepted it. Check the page yourself afterwards."
  ),
  arguments: z.object({
    sessionId: z.string().describe("The sessionId returned by browser_request_captcha_solve"),
  }).merge(MaxTokensSchema),
});

export const CancelCaptchaSolveTool = z.object({
  name: z.literal("browser_cancel_captcha_solve"),
  description: z.literal(
    "Cancel a captcha session and kill its link immediately. Use when you gave up, navigated away, or solved it another way — a live link to a logged-in browser should not outlive the reason it existed."
  ),
  arguments: z.object({
    sessionId: z.string().describe("The sessionId returned by browser_request_captcha_solve"),
  }).merge(MaxTokensSchema),
});

// ── Slipway: drive one browser from a phone ────────────────────────────────
//
// ⚠️ A Slipway link grants MORE than a captcha link and the description says so
// out loud, because the two look alike and only one of them is safe to hand
// around. A captcha session is one tab, ten minutes, single use. A Slipway
// session is every tab in ONE browser, for hours, reusable.
export const OpenSlipwayTool = z.object({
  name: z.literal("browser_open_slipway"),
  description: z.literal(
    "⛔ NOT THE SLIPWAY APP, despite the name. When Ben says \"open X in Slipway\" he means the Slipway browser app on his Android phone: use browser_create_tab on the connected peer with profileName 'slipway-phone' (isolated container by default; shared:true for his own Slipway profile), or browser_solve_on_phone to carry a signed-in source tab's session (cookies + storage) into a sealed phone tab, then browser_request_user_action when his hands are needed. Ben retired this link for hand-offs (2026-11-05); use it only when someone explicitly asks to remote-drive a desktop browser from a page. " +
    "Opens a remote-drive page: a phone-sized page that drives ONE attached browser — pick any of its attached tabs, see a live screenshot, send real taps (with press-and-hold), typing, scrolling and Enter, and start or stop a session recording. " +
    "Published as an ATC artifact so it works off-LAN with no VPN, and the link is sent to whoever will use it. " +
    "⚠️ THE LINK IS THE CREDENTIAL AND IT IS BROADER THAN A CAPTCHA LINK: its holder can read and drive EVERY tab OPEN IN the named browser (the picker lists them all and attaches on select) until it expires (default 8h) or you close it. It is bounded to that one browser and to that TTL, and to nothing else — no single-use, no rect clamp. Treat it accordingly and prefer a short ttlSeconds when the job is short. " +
    "⭐ PASS `agent`: the link notice is then sent AS you, so it appears in YOUR channel or thread rather than a bare DM. " +
    "Close it with browser_close_slipway the moment the job is done."
  ),
  arguments: z.object({
    extensionId: z
      .string()
      .describe("REQUIRED — the one browser this session may reach, from browser_list_attached_tabs's `extensions` array. There is no all-browsers mode: minting a second session is the only way to reach a second browser, deliberately."),
    label: z
      .string()
      .optional()
      .describe("Short name shown as the page heading, e.g. 'office Chrome'. Say which machine, or the holder is driving an anonymous browser."),
    tabTarget: z
      .union([z.number(), z.string()])
      .optional()
      .describe("Optional tab to start on. Omit and the holder picks from the live roster on the page."),
    ttlSeconds: z
      .number()
      .optional()
      .describe("How long the link stays live (default 28800 = 8h, min 60, max 86400). After this the session refuses everything."),
    notify: z
      .string()
      .optional()
      .describe("ATC subscriber to send the link to (default: the operator)."),
    agent: z
      .string()
      .optional()
      .describe("Your agent identifier. Decides which channel the link notice lands in, and is recorded as the session's requester."),
  }).merge(MaxTokensSchema),
});

export const CloseSlipwayTool = z.object({
  name: z.literal("browser_close_slipway"),
  description: z.literal(
    "End a Slipway session and kill its link immediately. Also stops a recording the session started. A live link that can drive a logged-in browser should not outlive the reason it existed."
  ),
  arguments: z.object({
    sessionId: z.string().describe("The sessionId returned by browser_open_slipway"),
  }).merge(MaxTokensSchema),
});

export const ListFetchedTool = z.object({
  name: z.literal("browser_list_fetched"),
  description: z.literal(
    "List files previously retrieved by browser_fetch_to_server — id, filename, size, content type, source URL, sha256 and when it landed. " +
    "Always returns `total` (how many files are indexed in all) alongside `count` (how many this call returned), so a short page is never mistakable for an empty store. " +
    "Page with `offset`. If a page would not fit the response token budget, rows are dropped and `truncatedForSize: true` says so — the answer stays valid JSON either way."
  ),
  arguments: z.object({
    limit: z.number().optional().describe("Maximum entries to return per page (default 50, max 500, newest first). ⚠️ A large limit may still return fewer rows than asked: the response has a token budget, and rows past it are dropped with `truncatedForSize: true` rather than being silently cut mid-object. Check `total` and `hasMore`, never `count` alone."),
    offset: z.number().optional().describe("How many entries to skip, for paging (default 0). Combine with `hasMore` and `total` from the previous response."),
  }).merge(MaxTokensSchema),
});

// Clipboard Tools
export const GetClipboardTool = z.object({
  name: z.literal("browser_get_clipboard"),
  description: z.literal("Read text from the clipboard"),
  arguments: TabTargetSchema.merge(MaxTokensSchema),
});

export const SetClipboardTool = z.object({
  name: z.literal("browser_set_clipboard"),
  description: z.literal("Write text to the clipboard"),
  arguments: z.object({
    text: z.string().describe("Text to write to the clipboard"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// History Tools
export const SearchHistoryTool = z.object({
  name: z.literal("browser_search_history"),
  description: z.literal("Search browsing history"),
  arguments: z.object({
    text: z.string().describe("Text to search for in history"),
    startTime: z
      .number()
      .optional()
      .describe("Start time in milliseconds since epoch"),
    endTime: z
      .number()
      .optional()
      .describe("End time in milliseconds since epoch"),
    maxResults: z
      .number()
      .optional()
      .describe("Maximum number of results to return (default: 100)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const GetHistoryVisitsTool = z.object({
  name: z.literal("browser_get_history_visits"),
  description: z.literal("Get visit details for a URL"),
  arguments: z.object({
    url: z.string().describe("URL to get visit history for"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const DeleteHistoryTool = z.object({
  name: z.literal("browser_delete_history"),
  description: z.literal("Delete specific URLs from history"),
  arguments: z.object({
    urls: z.array(z.string()).describe("URLs to delete from history"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const ClearHistoryTool = z.object({
  name: z.literal("browser_clear_history"),
  description: z.literal("Clear browsing history for a time range"),
  arguments: z.object({
    startTime: z
      .number()
      .describe("Start time in milliseconds since epoch"),
    endTime: z
      .number()
      .describe("End time in milliseconds since epoch"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// System Information Tools
export const GetVersionTool = z.object({
  name: z.literal("browser_get_version"),
  description: z.literal("Get browser version information"),
  arguments: TabTargetSchema.merge(MaxTokensSchema),
});

export const GetSystemInfoTool = z.object({
  name: z.literal("browser_get_system_info"),
  description: z.literal("Get system information including OS, platform, and architecture"),
  arguments: TabTargetSchema.merge(MaxTokensSchema),
});

export const GetBrowserInfoTool = z.object({
  name: z.literal("browser_get_browser_info"),
  description: z.literal("Get browser capabilities and information"),
  arguments: TabTargetSchema.merge(MaxTokensSchema),
});

// Network Tools
export const GetNetworkStateTool = z.object({
  name: z.literal("browser_get_network_state"),
  description: z.literal("Get current network connection state"),
  arguments: TabTargetSchema.merge(MaxTokensSchema),
});

export const SetNetworkConditionsTool = z.object({
  name: z.literal("browser_set_network_conditions"),
  description: z.literal("Set network throttling conditions for testing"),
  arguments: z.object({
    offline: z
      .boolean()
      .optional()
      .describe("Simulate offline mode (default: false)"),
    latency: z
      .number()
      .optional()
      .describe("Minimum latency in milliseconds (default: 0)"),
    downloadThroughput: z
      .number()
      .optional()
      .describe("Download throughput in bytes/sec (default: -1 for unlimited)"),
    uploadThroughput: z
      .number()
      .optional()
      .describe("Upload throughput in bytes/sec (default: -1 for unlimited)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const ClearCacheTool = z.object({
  name: z.literal("browser_clear_cache"),
  description: z.literal("Clear browser cache"),
  arguments: z.object({
    cacheStorage: z
      .boolean()
      .optional()
      .describe("Clear cache storage (default: true)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// Bookmark Tools
export const GetBookmarksTool = z.object({
  name: z.literal("browser_get_bookmarks"),
  description: z.literal("Get bookmarks from the browser"),
  arguments: z.object({
    parentId: z
      .string()
      .optional()
      .describe("Parent folder ID to get bookmarks from (default: root)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const CreateBookmarkTool = z.object({
  name: z.literal("browser_create_bookmark"),
  description: z.literal("Create a new bookmark"),
  arguments: z.object({
    title: z.string().describe("Bookmark title"),
    url: z.string().describe("Bookmark URL"),
    parentId: z
      .string()
      .optional()
      .describe("Parent folder ID (default: root)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const DeleteBookmarkTool = z.object({
  name: z.literal("browser_delete_bookmark"),
  description: z.literal("Delete a bookmark by ID"),
  arguments: z.object({
    id: z.string().describe("Bookmark ID to delete"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const SearchBookmarksTool = z.object({
  name: z.literal("browser_search_bookmarks"),
  description: z.literal("Search bookmarks by query"),
  arguments: z.object({
    query: z.string().describe("Search query"),
    maxResults: z
      .number()
      .optional()
      .describe("Maximum number of results (default: 100)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// Extension Management Tools
export const ListExtensionsTool = z.object({
  name: z.literal("browser_list_extensions"),
  description: z.literal("List all installed browser extensions"),
  arguments: TabTargetSchema.merge(MaxTokensSchema),
});

export const GetExtensionInfoTool = z.object({
  name: z.literal("browser_get_extension_info"),
  description: z.literal("Get detailed information about a specific extension"),
  arguments: z.object({
    id: z.string().describe("Extension ID"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const EnableExtensionTool = z.object({
  name: z.literal("browser_enable_extension"),
  description: z.literal("Enable a disabled extension"),
  arguments: z.object({
    id: z.string().describe("Extension ID to enable"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const DisableExtensionTool = z.object({
  name: z.literal("browser_disable_extension"),
  description: z.literal("Disable an enabled extension"),
  arguments: z.object({
    id: z.string().describe("Extension ID to disable"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// Macro Management Tools
export const StoreMacroTool = z.object({
  name: z.literal("browser_store_macro"),
  description: z.literal(
    "Store a new executable JavaScript macro for site-specific automation. " +
    "Macros are reusable routines that encapsulate common workflows. Two kinds: " +
    "`page` macros (default) run in the page's MAIN-world context via Runtime.evaluate — " +
    "they can do DOM work but can't trigger real OS input or call other browser_* tools. " +
    "`routine` macros run host-side in the mcp-server Node runtime with a `ctx` handle " +
    "that exposes the browser tool surface as awaitable calls (ctx.navigate, ctx.evaluate, " +
    "ctx.realisticClick, ctx.waitForUrl, ...). Routines can sequence real CDP input + " +
    "navigation + page-JS into a single reusable flow. SECURITY NOTE: routine macros " +
    "execute with full mcp-server process privileges (filesystem, network, env). Treat " +
    "routine-kind authoring as admin-equivalent — only store routines you'd run as the server."
  ),
  arguments: z.object({
    site: z.string().describe("Site domain (e.g., 'amazon.com') or '*' for universal macros"),
    category: z.string().describe("Macro category: 'search', 'extraction', 'navigation', 'interaction', 'form', 'util'"),
    name: z.string().describe("Human-readable macro name (unique per site)"),
    description: z.string().describe("What the macro does and when to use it"),
    parameters: z.record(z.object({
      type: z.enum(["string", "number", "boolean", "object", "array"]).describe("Parameter data type"),
      description: z.string().describe("What this parameter is for"),
      required: z.boolean().describe("Whether this parameter is required"),
      default: z.any().optional().describe("Default value if not provided"),
    })).describe("Macro parameters schema"),
    code: z.string().describe(
      "JavaScript function code. Page-kind: `(params) => { /* page-JS, DOM only */ return result; }`. " +
      "Routine-kind: `async (params, ctx) => { /* sequence ctx.* tool calls + JS */ return result; }`."
    ),
    kind: z.enum(["page", "routine"]).optional().describe(
      "Execution model. 'page' (default) = legacy in-page eval, DOM-only, no real input. " +
      "'routine' = host-side runner with ctx tool handle (navigate/evaluate/realisticClick/" +
      "waitForUrl/etc.) composable inside the macro. Routines are admin-trust code."
    ),
    returnType: z.string().describe("Description of what the macro returns"),
    reliability: z.enum(["high", "medium", "low", "untested"]).optional().describe("Reliability rating (default: untested)"),
    tags: z.array(z.string()).optional().describe("Tags for filtering and search"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const ListMacrosTool = z.object({
  name: z.literal("browser_list_macros"),
  description: z.literal("List available macros with optional filtering by site, category, or tags. Returns macro metadata without the code."),
  arguments: z.object({
    site: z.string().optional().describe("Filter by site domain or '*' for universal"),
    category: z.string().optional().describe("Filter by category: search, extraction, navigation, interaction, form, util"),
    tags: z.array(z.string()).optional().describe("Filter by tags (returns macros matching ANY tag)"),
    search: z.string().optional().describe("Search in name and description"),
    reliability: z.enum(["high", "medium", "low", "untested"]).optional().describe("Filter by reliability rating"),
    limit: z.number().optional().describe("Maximum number of results (default: 50)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const GetMacroTool = z.object({
  name: z.literal("browser_get_macro"),
  description: z.literal("Fetch a stored macro's full source by id, including the JavaScript code body, parameter schema, description, usage statistics, and reliability rating. Read-only — use this to inspect or iterate on a macro before patching with browser_update_macro. Complements browser_list_macros (which returns metadata only)."),
  arguments: z.object({
    id: z.string().describe("Macro ID to fetch"),
  }).merge(MaxTokensSchema),
});

export const ExecuteMacroTool = z.object({
  name: z.literal("browser_execute_macro"),
  description: z.literal("Execute a stored macro by ID with provided parameters. The macro runs in the page context and returns the result. Pass timeout_ms (default 30000, max 120000) to extend the WebSocket-level wait for long-running macros — the previous default 30s ceiling could not be overridden from the caller."),
  arguments: z.object({
    id: z.string().describe("Macro ID to execute"),
    params: z.record(z.any()).optional().describe("Parameters to pass to the macro function"),
    timeout_ms: z.number().int().positive().max(120000).optional().describe("WebSocket-level timeout for this call in ms (default 30000, max 120000). Use for macros known to take longer than 30s (e.g. multi-step network waits)."),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const UpdateMacroTool = z.object({
  name: z.literal("browser_update_macro"),
  description: z.literal("Update an existing macro. Creates a new version while preserving the old one. Only the owner can update macros."),
  arguments: z.object({
    id: z.string().describe("Macro ID to update"),
    description: z.string().optional().describe("Updated description"),
    parameters: z.record(z.object({
      type: z.enum(["string", "number", "boolean", "object", "array"]),
      description: z.string(),
      required: z.boolean(),
      default: z.any().optional(),
    })).optional().describe("Updated parameters schema"),
    code: z.string().optional().describe("Updated JavaScript code"),
    kind: z.enum(["page", "routine"]).optional().describe(
      "Promote/demote between execution kinds (see browser_store_macro for semantics). Omit to leave unchanged."
    ),
    returnType: z.string().optional().describe("Updated return type description"),
    reliability: z.enum(["high", "medium", "low", "untested"]).optional().describe("Updated reliability rating"),
    tags: z.array(z.string()).optional().describe("Updated tags"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const DeleteMacroTool = z.object({
  name: z.literal("browser_delete_macro"),
  description: z.literal("Delete a macro by ID. This action cannot be undone. Only the owner can delete macros."),
  arguments: z.object({
    id: z.string().describe("Macro ID to delete"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const RealisticMouseMoveTool = z.object({
  name: z.literal("browser_realistic_mouse_move"),
  description: z.literal("Move mouse cursor along a natural bezier curve path to target coordinates. More human-like than instant positioning. Uses CDP Input domain for OS-level events."),
  arguments: z.object({
    x: z.number().describe("Target X coordinate"),
    y: z.number().describe("Target Y coordinate"),
    duration: z.number().optional().describe("Movement duration in milliseconds (default: 500)"),
    currentX: z.number().optional().describe("Current mouse X position (default: 0)"),
    currentY: z.number().optional().describe("Current mouse Y position (default: 0)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const RealisticClickTool = z.object({
  name: z.literal("browser_realistic_click"),
  description: z.literal("Perform a realistic click at coordinates with human-like timing and optional mouse movement. Supports double-clicks. Uses CDP Input domain for OS-level events. ⛔ x/y ARE CSS PIXELS OF THE VIEWPORT, NOT OF THE PAGE. A point below the fold cannot reach the element you measured: it hit-tests to whatever occupies that screen position, or to nothing, and CDP reports success either way. MEASURED 2026-10-21 on Amazon's buy box (viewport 1280x598): #add-to-cart-button's own rect centre is y=710 at scrollY 0, outside the viewport, where elementFromPoint returns null — clicks landed on an unrelated DIV that merely sat at those coordinates, and the failure was misdiagnosed three times (isTrusted, then Retina/DPR, then an overlay) before anyone checked the viewport. This tool now REFUSES an out-of-viewport point instead of silently missing. ⇒ browser_scroll_to_element FIRST, then RE-READ getBoundingClientRect after the scroll settles — a rect read in the same call as the scroll is already stale. ⭐ CHEAPER PATH: on a native INPUT type=submit a plain .click() via browser_evaluate submits the form and bypasses hit testing entirely, so coordinates are not needed at all (memo 66689ec6); the coordinate path is for controls whose behaviour hangs off a JS handler. ⚠️ If the response says Page.bringToFront FAILED, the click may have landed on a different tab — verify the effect and do not blind-retry an irreversible control."),
  arguments: z.object({
    x: z.number().describe("Target X coordinate to click"),
    y: z.number().describe("Target Y coordinate to click"),
    button: z.enum(["left", "right", "middle"]).optional().describe("Mouse button to click (default: 'left')"),
    clickCount: z.number().optional().describe("Number of clicks - 1 for single, 2 for double (default: 1)"),
    moveFirst: z.boolean().optional().describe("Whether to move mouse to position first with bezier curve (default: true)"),
    moveDuration: z.number().optional().describe("Duration of mouse movement in ms if moveFirst is true (default: 300)"),
    currentX: z.number().optional().describe("Current mouse X position for movement calculation (default: 0)"),
    currentY: z.number().optional().describe("Current mouse Y position for movement calculation (default: 0)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const RealisticTypeTool = z.object({
  name: z.literal("browser_realistic_type"),
  description: z.literal("Type text with realistic human-like timing and optional typos. Variable delays between keystrokes. Uses CDP Input domain for OS-level keyboard events."),
  arguments: z.object({
    text: z.string().describe("Text to type"),
    minDelay: z.number().optional().describe("Minimum delay between keystrokes in ms (default: 50)"),
    maxDelay: z.number().optional().describe("Maximum delay between keystrokes in ms (default: 150)"),
    mistakeChance: z.number().optional().describe("Probability of making a typo that gets corrected, 0-1 (default: 0)"),
    pressEnter: z.boolean().optional().describe("Whether to press Enter after typing (default: false)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// ==================== VIDEO RECORDING TOOLS ====================

export const StartVideoRecordingTool = z.object({
  name: z.literal("browser_start_video_recording"),
  description: z.literal(
    "Start recording video of the current tab using Chrome's tab capture API. " +
    "Records a WebM video of exactly what is visible in the tab. " +
    "After starting, use any browser interaction tools (scroll, click, mouse move, type, navigate) to create scripted page interactions — all will be captured in the video. " +
    "Call browser_stop_video_recording when done to save the video to a file."
  ),
  arguments: z.object({}).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const StopVideoRecordingTool = z.object({
  name: z.literal("browser_stop_video_recording"),
  description: z.literal(
    "Stop the active tab video recording and save it to a file. " +
    "Returns the path to the saved WebM video file. " +
    "The video captures everything that happened in the tab since browser_start_video_recording was called."
  ),
  arguments: z.object({
    output_path: z
      .string()
      .optional()
      .describe("File path to save the video. Defaults to /tmp/unibrowse_video_<timestamp>.webm"),
    // TabTargetSchema was missing here while browser_start_video_recording had
    // it — so a caller could START a recording on a named extension and then
    // have no way to say which browser to STOP. In a multi-extension setup
    // wsFor() then threw "Multiple extensions are connected", and the schema
    // offered no field to satisfy it. Additive and optional; nothing breaks.
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// ==================== MULTI-TAB MANAGEMENT TOOLS ====================

export const ListAttachedTabsTool = z.object({
  name: z.literal("browser_list_attached_tabs"),
  description: z.literal(
    "List all tabs that have debugger attached with their labels and IDs. " +
    "Use this to find valid tabTarget values for browser_navigate, browser_snapshot, browser_click, and all other tab-targeting operations. " +
    "Only attached tabs can be targeted — use browser_attach_tab or browser_create_tab to attach new tabs. " +
    "URL query-string values and fragments are redacted by default (origin, path and parameter names are kept) because a long-attached tab " +
    "puts its URL into every caller's context; pass fullUrls:true if you genuinely need them."
  ),
  arguments: z.object({
    live: z
      .boolean()
      .optional()
      .describe(
        "DEFAULTS TRUE since 2026-09-26 — liveUrl/liveTitle are read from Chrome's CURRENT tab state and returned with urlChanged/titleChanged flags unless you pass live:false. ⛔ The plain `url` and `title` fields are captured when a tab is ATTACHED and are NEVER updated on navigation — a tab that has since navigated still reports the page it left, and that stale value fails TOWARD 'nothing to fix'. Two seats were bitten with this caveat already written here, so the default now carries it instead of the documentation. Pass live:false only when you want the bare roster and will not match on url or title. Costs one chrome.tabs.get per attached tab (no CDP, no page evaluation). ⚠️ An extension on a build predating this option returns no live fields at all; the response says LIVE STATE UNAVAILABLE rather than implying agreement."
      ),
    // ⛔ ADDED 2026-10-08 BECAUSE ITS ABSENCE WAS INVISIBLE. This tool
    // aggregates across every connected extension, and callers reasonably
    // assumed the `extensionId` they pass to every OTHER tab tool narrowed
    // this one too. It did not exist here, so zod STRIPPED it and the call
    // returned all 16 tabs across 6 browsers with no error and no hint —
    // a plausible wrong answer, which is the expensive kind. `alpaca` hit it
    // 2026-10-08 while diagnosing a tab on office's desktop Chrome.
    // ⚠️ An UNKNOWN id is now an ERROR that lists the registered ids, never an
    // empty list: "no tabs on that browser" and "that browser is not connected"
    // are different facts and only one of them is actionable.
    extensionId: z.string().optional().describe(
      "Return only tabs attached on this extension (browser). Omit for the union across every connected extension, which is the default. " +
      "Get the id from the `extensions` array of this tool's own response or from browser_launch_isolated_chrome. " +
      "An id that matches no connected extension is an error listing the ids that do exist — it never returns an empty list."
    ),
    // ⛔ Opt-IN, never opt-out. A tab attached and left broadcasts its query
    // string to every agent that lists tabs, and on 2026-08-17 that was a
    // stranger's full billing identity landing in
    // two seats' contexts. A default-full flag would have left the exposure in
    // place for everyone who never read this schema, which is everyone.
    fullUrls: z.boolean().optional().describe(
      "Return unredacted URLs including query-string values and fragments. Default false. " +
      "Only set this when you need a specific parameter value — the redacted form keeps origin, path and parameter names, " +
      "which is enough to identify a tab."
    ),
  }).merge(MaxTokensSchema),
});

export const SetTabLabelTool = z.object({
  name: z.literal("browser_set_tab_label"),
  description: z.literal(
    "Set or update a tab's label. Labels are used to identify tabs in a human-readable way."
  ),
  arguments: z.object({
    tabTarget: z
      .union([z.number(), z.string()])
      .describe("Tab identifier (tab ID or current label) of the tab to update"),
    label: z.string().describe("The new label for the tab"),
  }).merge(ExtensionIdSchema).merge(MaxTokensSchema),
});

export const DetachTabTool = z.object({
  name: z.literal("browser_detach_tab"),
  description: z.literal(
    "Detach debugger from a specific tab. This removes the tab from the list of attached tabs. Accepts either a numeric tabId or a tabTarget label."
  ),
  arguments: z.object({
    tabId: z.number().optional().describe("Numeric Chrome tab ID to detach"),
    tabTarget: z.union([z.string(), z.number()]).optional().describe("Tab label or ID (resolves via attached tab registry)"),
  }).merge(ExtensionIdSchema).merge(MaxTokensSchema).refine(d => d.tabId !== undefined || d.tabTarget !== undefined, {
    message: "Provide either tabId (number) or tabTarget (label/id)",
  }),
});

export const GetActiveTabTool = z.object({
  name: z.literal("browser_get_active_tab"),
  description: z.literal(
    "Get information about the currently active (last-used) tab. " +
    "Returns tab ID, label, URL, and last used timestamp."
  ),
  arguments: z.object({}).merge(ExtensionIdSchema).merge(MaxTokensSchema),
});

export const AttachTabTool = z.object({
  name: z.literal("browser_attach_tab"),
  description: z.literal(
    "Attach debugger to a browser tab. Can attach to an existing tab by ID or open a new tab with a URL. " +
    "Use this to start controlling a tab before performing operations on it. When you pass `agent`, the tab " +
    "is reserved to you and other agents will get a tab-reserved error on attempted control."
  ),
  arguments: z.object({
    tabId: z
      .number()
      .optional()
      .describe("The tab ID to attach to (if attaching to existing tab)"),
    autoOpenUrl: z
      .string()
      .optional()
      .describe("URL to open in a new tab and attach to (if opening new tab)"),
    label: z
      .string()
      .optional()
      .describe("Optional label to assign to the tab after attaching"),
    agent: z
      .string()
      .optional()
      .describe("Your agent identifier; if supplied, the attached tab is reserved to you."),
    takeover: z
      .boolean()
      .optional()
      .describe("When attaching to a tab already reserved by a different agent, set true to forcibly transfer ownership."),
  }).merge(ExtensionIdSchema).merge(MaxTokensSchema),
});

export const ReserveTabTool = z.object({
  name: z.literal("browser_reserve_tab"),
  description: z.literal(
    "Explicitly reserve an already-attached tab for an agent. Useful when claiming a tab someone else created or previously released. " +
    "Requires `agent`. Returns tab-reserved if another agent owns it and `takeover` isn't set; pass takeover:true to forcibly transfer (logged in tab history)."
  ),
  arguments: z.object({
    tabTarget: z.union([z.number(), z.string()]).describe("Tab ID or label to reserve"),
    agent: z.string().describe("Your agent identifier"),
    takeover: z.boolean().optional().describe("Forcibly take over from the current owner"),
  }).merge(ExtensionIdSchema).merge(MaxTokensSchema),
});

// ⛔ A MODAL DIALOG BLOCKS THE RENDERER, SO EVERY OTHER TOOL STOPS ANSWERING.
// This one is served by the browser process, which is why it still works when
// evaluate, click, screenshot and close_tab are all timing out. Reported as a
// missing capability by `freelance` 2026-10-10 after two desktop tabs became
// undrivable and unclosable behind what was almost certainly a beforeunload
// prompt.
export const HandleDialogTool = z.object({
  name: z.literal("browser_handle_dialog"),
  description: z.literal(
    "Accept or dismiss a modal JavaScript dialog (alert, confirm, prompt, or a beforeunload 'Leave site?' prompt) " +
    "that is blocking a tab. ⭐ USE THIS WHEN EVERY CALL TO ONE TAB TIMES OUT AND NOTHING ELSE WORKS, INCLUDING " +
    "browser_close_tab: a tab-modal dialog blocks that tab's renderer, so every page tool stops responding while " +
    "the rest of the browser stays healthy. This command is handled by the browser process rather than the blocked " +
    "renderer, so it gets through. ⚠️ 'No dialog is showing' is returned as a successful answer with " +
    "dialogPresent:false, not as an error — which also makes it the cheapest way to RULE OUT a dialog as the cause."
  ),
  arguments: z.object({
    tabTarget: z.union([z.number(), z.string()]).describe("Tab ID or label whose dialog to handle"),
    accept: z.boolean().optional().describe("true (default) accepts the dialog — OK on an alert, Leave on a beforeunload prompt. false dismisses it: Cancel, or Stay on the page."),
    promptText: z.string().optional().describe("Text to enter, for a window.prompt() dialog only. Ignored by alert/confirm/beforeunload."),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const ReleaseTabTool = z.object({
  name: z.literal("browser_release_tab"),
  description: z.literal(
    "Release the reservation on a tab so another agent can claim it. The owner is logged in the tab's history. " +
    "If `agent` is supplied, only the matching owner may release; if omitted, the release is permissive."
  ),
  arguments: z.object({
    tabTarget: z.union([z.number(), z.string()]).describe("Tab ID or label to release"),
    agent: z.string().optional().describe("Your agent identifier (must match the current owner unless omitted)"),
  }).merge(ExtensionIdSchema).merge(MaxTokensSchema),
});

// ==================== RECORDINGS TOOLS ====================

const RecordingStepSchema = z.object({
  id: z.number().describe("1-based sequential step ID"),
  type: z.string().describe("Interaction type: click, input, keydown, scroll, etc."),
  timestamp: z.number().describe("Milliseconds offset from recording startTime"),
  url: z.string().optional().describe("Page URL when this step occurred"),
  element: z.object({
    selector: z.string().optional(),
    tagName: z.string().optional(),
    text: z.string().optional(),
    value: z.string().optional(),
  }).optional().describe("Element context"),
  note: z.string().optional().describe("User annotation for this step"),
  value: z.string().optional().describe("Input value (for input/change events)"),
  key: z.string().optional().describe("Key name (for keydown events)"),
  x: z.number().optional().describe("Click X coordinate"),
  y: z.number().optional().describe("Click Y coordinate"),
  scrollX: z.number().optional(),
  scrollY: z.number().optional(),
  // Selector capture step fields (type === 'selector_capture')
  name: z.string().optional().describe("User-assigned name for the captured data point"),
  description: z.string().optional().describe("What this selector captures"),
  selector: z.string().optional().describe("The chosen CSS selector"),
  matchCount: z.number().optional().describe("Number of page elements matched"),
  selectorOptions: z.array(z.object({
    strategy: z.string(),
    selector: z.string(),
    count: z.number(),
  })).optional(),
  elements: z.array(z.object({
    tagName: z.string(),
    text: z.string().optional(),
  })).optional(),
  region: z.object({
    x: z.number(), y: z.number(), width: z.number(), height: z.number()
  }).optional(),
});

export const SaveRecordingTool = z.object({
  name: z.literal("browser_save_recording"),
  description: z.literal(
    "Save a user interaction recording to MongoDB for later retrieval by agents. " +
    "Called internally by the extension after the user reviews and confirms a recording."
  ),
  arguments: z.object({
    sessionId: z.string().describe("Session ID from the recording session"),
    title: z.string().describe("User-provided title for the recording"),
    description: z.string().optional().describe("Optional description of what the recording demonstrates"),
    tags: z.array(z.string()).optional().describe("Tags for categorization and search"),
    startUrl: z.string().optional().describe("URL where the recording started"),
    startTime: z.number().describe("Unix timestamp (ms) when recording started"),
    endTime: z.number().describe("Unix timestamp (ms) when recording ended"),
    duration: z.number().describe("Recording duration in milliseconds"),
    steps: z.array(RecordingStepSchema).describe("Array of recorded interaction steps"),
  }),
});

export const ListRecordingsTool = z.object({
  name: z.literal("browser_list_recordings"),
  description: z.literal(
    "List saved session recordings from MongoDB. Returns metadata for each: title, description, tags, " +
    "startUrl, duration, pages visited, network request count, interaction count, and annotations. " +
    "Use browser_get_recording with includeEvents=true to get full events for analysis."
  ),
  arguments: z.object({
    search: z.string().optional().describe("Search term to match against title and description"),
    tags: z.array(z.string()).optional().describe("Filter by tags (returns recordings matching any tag)"),
    startUrl: z.string().optional().describe("Filter by starting URL (partial match)"),
    limit: z.number().optional().describe("Maximum number of results to return (default: 50)"),
  }).merge(MaxTokensSchema),
});

export const GetRecordingTool = z.object({
  name: z.literal("browser_get_recording"),
  description: z.literal(
    "Get a saved session recording by ID. Returns metadata by default. " +
    "Use includeInteractions/includeNetwork/includeStats to fetch event data, with optional filtering by time range, " +
    "interaction type, selector, URL pattern, HTTP method/status, and limit/offset pagination. " +
    "includeEvents=true is shorthand for includeInteractions+includeNetwork. " +
    "Use browser_list_recordings to find IDs."
  ),
  arguments: z.object({
    id: z.string().describe("The recording ID to retrieve"),
    // what to include
    includeEvents: z.boolean().optional().describe("Shorthand for includeInteractions=true + includeNetwork=true."),
    includeInteractions: z.boolean().optional().describe("Include user interaction events (clicks, scrolls, inputs, navigations)."),
    includeNetwork: z.boolean().optional().describe("Include network request/response entries."),
    includeStats: z.boolean().optional().describe("Include summary statistics: counts by interaction type, top URLs, network error rate, time span."),
    includeAnnotations: z.boolean().optional().describe(
      "Include user-drawn annotations (pencil / rectangle / lasso) captured during the recording. " +
      "Each annotation has: id, timestamp, tool, shape, bbox, viewport, domTargets (ranked list of " +
      "DOM elements under the shape — xpath + css + text), note, pageUrl, pageTitle, and " +
      "screenshotPng (base64 PNG of the cropped area, often 100-300KB). Agents use this to understand " +
      "what ben highlighted + what he wants done."
    ),
    annotationStripScreenshots: z.boolean().optional().describe(
      "When includeAnnotations is true, drop the base64 screenshot PNGs from each annotation (keep " +
      "only metadata + shape + note + domTargets). Use this when you just want the annotation list for " +
      "navigation and don't need the visuals — saves response token budget."
    ),
    // time range
    startTime: z.number().optional().describe("Filter events at or after this Unix timestamp (ms)."),
    endTime: z.number().optional().describe("Filter events at or before this Unix timestamp (ms)."),
    // interaction filters
    interactionTypes: z.array(z.string()).optional().describe("Filter interactions by kind, e.g. ['click', 'scroll', 'mousemove', 'dom_mutation', 'keydown', 'navigate']."),
    selectorPattern: z.string().optional().describe("Regex applied to interaction selector strings."),
    // network filters
    networkUrlPattern: z.string().optional().describe("Regex applied to network entry URLs."),
    networkMethod: z.string().optional().describe("Filter network entries by HTTP method (GET, POST, etc.)."),
    networkStatusMin: z.number().optional().describe("Keep network entries with status >= this value."),
    networkStatusMax: z.number().optional().describe("Keep network entries with status <= this value."),
    // pagination
    limit: z.number().optional().describe("Max interactions or network entries to return (default: 100)."),
    offset: z.number().optional().describe("Skip first N results for pagination (default: 0)."),
    // body size controls — finance reported a single 80KB+ response body blowing
    // past MCP's 25k-token cap even with limit=30. Two knobs:
    bodyMaxBytes: z.number().optional().describe(
      "Truncate each request/response body to this many bytes (default: no truncation). " +
      "When applied, the truncated body has `...[truncated N more bytes]` appended so the " +
      "consumer knows it's incomplete. Use this to inspect many entries without hitting the " +
      "MCP response token cap (~25k)."
    ),
    excludeBodies: z.boolean().optional().describe(
      "When true, requestBody and responseBody are dropped entirely from network entries; " +
      "headers, status, URL, method, and timing are preserved. Use for metadata-only sweeps " +
      "(find candidate URLs/methods first, then re-fetch with bodyMaxBytes for specific ones)."
    ),
  }).merge(MaxTokensSchema),
});

export const UpdateRecordingTool = z.object({
  name: z.literal("browser_update_recording"),
  description: z.literal(
    "Update the title, description, or tags of a saved session recording. " +
    "Use this to annotate sessions after reviewing them."
  ),
  arguments: z.object({
    id: z.string().describe("The recording ID to update"),
    title: z.string().optional().describe("New title for the recording"),
    description: z.string().optional().describe("Description of what this session demonstrates"),
    tags: z.array(z.string()).optional().describe("Tags for categorization (replaces existing tags)"),
  }).merge(MaxTokensSchema),
});

export const DeleteRecordingTool = z.object({
  name: z.literal("browser_delete_recording"),
  description: z.literal(
    "Delete a saved user interaction recording by ID."
  ),
  arguments: z.object({
    id: z.string().describe("The recording ID to delete"),
  }).merge(MaxTokensSchema),
});

export const GetRecordingScreenshotTool = z.object({
  name: z.literal("browser_get_recording_screenshot"),
  description: z.literal(
    "Get a screenshot of a session recording at a specific timestamp. " +
    "Two modes: 'video' extracts a frame from the recorded video using ffmpeg (fast, full-page); " +
    "'dom' replays rrweb events in a live browser tab and screenshots the reconstructed DOM " +
    "(supports selector highlighting, works even without video). " +
    "'auto' uses video if available, falls back to dom. " +
    "Returns a PNG image. Use browser_get_recording to find timestamps from interactions/network entries."
  ),
  arguments: z.object({
    id: z.string().describe("Recording ID"),
    timestamp: z.number().describe("Unix timestamp in ms to render. Use 0 for the start of the recording."),
    selector: z.string().optional().describe("CSS selector to highlight in the DOM replay (dom/auto mode). Draws a red outline around the matched element."),
    mode: z.enum(["video", "dom", "auto"]).optional().describe("Screenshot source: 'video' (ffmpeg frame), 'dom' (rrweb replay), 'auto' (default — video if available, else dom)."),
    tabId: z.number().optional().describe("For video mode with multi-tab recordings: which tab's video to use. Defaults to primaryTabId."),
  }).merge(MaxTokensSchema),
});

// ==================== SESSION RECORDING TOOLS ====================

export const StartSessionRecordingTool = z.object({
  name: z.literal("browser_start_session_recording"),
  description: z.literal(
    "Start a rich session recording on the targeted browser tab. Captures: full DOM mutations (rrweb), " +
    "all XHR/fetch network traffic with request/response bodies, mouse interactions, and tab video. " +
    "Survives cross-domain navigation — if the recorded tab navigates, the recording follows it. " +
    "Returns a sessionId. Use browser_stop_session_recording when done — the review URL is returned " +
    "and a review tab opens automatically (pass openReview:false on stop to suppress). " +
    "Pin to a specific browser via extensionId in multi-extension mode; use tabTarget to record a " +
    "non-active tab. Agents can use this to show ben what they did during a multi-step flow."
  ),
  arguments: z.object({}).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const StopSessionRecordingTool = z.object({
  name: z.literal("browser_stop_session_recording"),
  description: z.literal(
    "Stop ONE session recording, save its captured data (DOM events, network traffic, video) to the " +
    "server, and return the review URL. Recordings are per-tab and SEVERAL can run at once: name which " +
    "one with sessionId, or with tabTarget to stop whichever recording covers that tab. If exactly one " +
    "is live you may omit both. ⛔ If several are live and you name neither, this REFUSES and lists them " +
    "rather than guessing — stopping the wrong session destroys the wrong evidence. " +
    "By default a review tab opens automatically; pass openReview:false to suppress (useful for headless " +
    "agent flows). Review URL is always returned in the response regardless."
  ),
  arguments: z.object({
    openReview: z.boolean().optional().describe(
      "Whether to auto-open the review page in a new tab when the recording stops (default: true). " +
      "Pass false for headless / programmatic flows that just want the reviewUrl back without polluting " +
      "the browser with a new tab."
    ),
    sessionId: z.string().optional().describe(
      "Which recording to stop, as returned by browser_start_session_recording. Required when more " +
      "than one recording is live, unless you identify it by tabTarget instead."
    ),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const GetSessionRecordingStateTool = z.object({
  name: z.literal("browser_get_session_recording_state"),
  description: z.literal(
    "List the session recordings in progress on the targeted browser. Recordings are per-tab and " +
    "several can run at once, so this returns { isRecording, count, recordings: [...] } — `recordings` " +
    "is ALWAYS an array, one entry per live recording with its sessionId, tabId, elapsedMs and event " +
    "counts. Pass tabTarget to ask only about the recording covering that tab. Use it before stopping " +
    "to learn which sessionId you mean, or at the start of a flow to avoid double-starting a tab."
  ),
  arguments: z.object({}).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// ==================== CHROME LAUNCHER TOOL ====================

export const LaunchIsolatedChromeTool = z.object({
  name: z.literal("browser_launch_isolated_chrome"),
  description: z.literal(
    "Launch Chrome in isolated mode with the Browser MCP extension pre-loaded. " +
    "⛔ NOT FOR ACCOUNT SIGNUP OR LOGIN (Ben, #freelance-bids 2026-11-17): a fresh container browser is what " +
    "identity-fraud scoring rejects (Ohio OH|ID refused two sidecar signups as fraud). Accounts go to a drover " +
    "profile ALWAYS (`drover` skill); if drover fails, DM the unibrowse seat for Pushbuild Connect human mode; Slipway last. " +
    "Creates an isolated profile separate from your main browser, useful for testing, " +
    "automation, and development. The extension will auto-connect to the MCP server."
  ),
  arguments: z.object({
    profileName: z
      .string()
      .optional()
      .describe("Name for the isolated profile (default: 'unibrowse-test'). " +
               "Each profile is stored separately in .chrome-profiles/"),
    url: z
      .union([z.string(), z.array(z.string())])
      .optional()
      .describe("URL or array of URLs to open on launch (default: chrome://extensions/)"),
    width: z
      .number()
      .optional()
      .describe("Window width in pixels"),
    height: z
      .number()
      .optional()
      .describe("Window height in pixels"),
    headless: z
      .boolean()
      .optional()
      .describe(
        "Launch in headless / no-user-window-pollution mode (default: false). " +
        "When the chromium-host sidecar is active (UNIBROWSE_CHROMIUM_HOST set on the server), " +
        "`headless: true` routes through the sidecar with Xvfb-headful rendering — giving you " +
        "a fully isolated chromium (no user-Chrome interaction) AND a real-browser fingerprint " +
        "that defeats Auth0/Cloudflare/Akamai anti-bot gates. If you specifically need the " +
        "lighter --headless=new flag (faster, but detectable, suitable only for pure scraping " +
        "where anti-bot doesn't matter), pass `realHeadless: true` as well."
      ),
    realHeadless: z
      .boolean()
      .optional()
      .describe(
        "Opt into chromium's `--headless=new` flag instead of Xvfb-headful when `headless: true` " +
        "is set and the sidecar is active. Lighter / faster, but anti-bot detectable. Only useful " +
        "for pure scraping where the target doesn't fingerprint headless Chrome."
      ),
    autoAttach: z
      .boolean()
      .optional()
      .describe(
        "After spawn, automatically attach the URL tab(s) to the unibrowse debugger so the agent " +
        "can immediately drive them with browser_navigate/evaluate/click/etc without a separate " +
        "browser_attach_tab call. Default true. When true, the response includes `tabId` (first url) " +
        "and `tabIds` (all urls). When false (or when no url was provided), only `extensionId` is " +
        "returned and the caller must attach explicitly."
      ),
    agent: z
      .string()
      .optional()
      .describe(
        "Your agent identifier. When supplied, attached tabs are reserved to you so other agents " +
        "can't drive them without takeover. Forwarded to the implicit browser_create_tab calls " +
        "that auto-attach the launch URLs."
      ),
    freshProfile: z
      .boolean()
      .optional()
      .describe("Always start with a fresh profile, DELETING any existing data (cookies, history, auth). " +
               "Default: TRUE — note the destructive value is the default. Set to false to persist " +
               "profile data between sessions. Profiles on the sidecar's persistent allowlist refuse " +
               "to be wiped by this flag alone; see forceProfileName."),
    proxy: z
      .string()
      .optional()
      .describe(
        "Route THIS isolated browser's traffic through a proxy, e.g. 'http://172.17.0.1:18889' or " +
        "'socks5://10.0.0.5:1080'. Scoped to the launched profile only — it never touches the host's " +
        "main Chrome or any other extension. Accepts host:port or scheme://host:port (http, https, " +
        "socks4, socks5); credentials in the URL are REFUSED. " +
        "⛔ PASS THE PORT YOU WERE GIVEN, never a remembered one: the VPN side allocates it per " +
        "exit and a reroll is not port-stable, so a hardcoded port breaks silently as an unproxied " +
        "launch. ⚠️ A proxy whose killswitch blocks LAN egress would also block this extension's own " +
        "WebSocket to the mcp-server, so the server's host is added to the bypass list automatically " +
        "— see proxyBypassList before overriding it."
      ),
    sidecar: z
      // ⛔ NOT AN ENUM. Routing has supported deployment-named sidecars since
      // UNIBROWSE_SIDECARS existed, but this arg hardcoded two names, so the k8s
      // sidecar was addressable in src/utils/sidecars.ts and UNSELECTABLE from
      // every call site — configured, reachable, and impossible to ask for.
      // Validation is not lost: sidecarByName() throws and LISTS what is
      // configured, which is a better error than a schema rejection because it
      // names the available targets on the server actually serving the call.
      .string()
      .optional()
      .describe(
        "Which chromium-host sidecar to launch in, when more than one is configured. " +
        "`alpine` is Chromium 150, pinned and unrebuildable (its alpine package is gone) — the long-standing default. " +
        "`chrome` is Chrome for Testing 155. " +
        "Further names come from the deployment's UNIBROWSE_SIDECARS, so the set is per-server; " +
        "pass an unknown one and the error lists what this server has. " +
        "⚠️ A chromium version is part of the automation contract: a macro recorded against one build can behave " +
        "differently on another, and the version is also part of the fingerprint an anti-bot gate reads. " +
        "⛔ DO NOT move an existing profile between them casually — pick one per profile and stay there. " +
        "Omit it to get the default, which is what every caller got before this existed."
      ),
    proxyAuth: z
      .object({
        username: z.string().describe("Proxy username from the lease."),
        password: z.string().describe("Proxy password from the lease."),
      })
      .optional()
      .describe(
        "Credentials for a proxy that requires authentication, e.g. a VPN lease URL's user:pass. " +
        "⭐ PASS THEM HERE, NOT IN `proxy` — chrome's --proxy-server flag cannot carry a password and " +
        "a spec containing one is refused, because a command line is world-readable via `ps`. These " +
        "never reach the sidecar or any command line: the extension collects them over the LAN using " +
        "a single-use nonce and answers the 407 itself via chrome.webRequest.onAuthRequired. " +
        "⚠️ They come to rest in the profile's chrome.storage.local, which already holds its cookies — " +
        "so a profile directory copied elsewhere carries the lease with it. " +
        "⛔ Requires a NAMED persistent profile: an ephemeral one has no stable identity to deliver to."
      ),
    proxyBypassList: z
      .string()
      .optional()
      .describe(
        "Semicolon-separated hosts/CIDRs that must NOT go through `proxy`. Defaults to loopback, " +
        "the mcp-server host and the RFC1918/link-local ranges, which is what keeps the extension " +
        "able to reach the server and LAN fetches working under a killswitch VPN. " +
        "⛔ OVERRIDING THIS REPLACES THE DEFAULT, it does not add to it — the mcp-server host is " +
        "re-appended regardless, because losing it presents as the proxy being broken rather than as " +
        "a bypass mistake. Ignored unless `proxy` is set."
      ),
    forceProfileName: z
      .string()
      .optional()
      .describe("Override for wiping a PERSISTENT profile with freshProfile:true. Must equal profileName " +
               "verbatim, which is deliberate friction: a plain boolean force flag gets set once in a " +
               "wrapper and silently inherited by every later call. Persistent profiles hold long-lived " +
               "auth that is expensive to rebuild — prefer a freshProfile:false restart, which reuses the " +
               "profile and self-heals. Overrides are logged and the owning session is DM'd."),
  }).merge(MaxTokensSchema),
});

export const CloseIsolatedChromeTool = z.object({
  name: z.literal("browser_close_isolated_chrome"),
  description: z.literal(
    "Shut down an isolated chromium launched by browser_launch_isolated_chrome, freeing its processes " +
    "and its paired Xvfb display. This is the destroy counterpart to that tool — without it every " +
    "launched instance leaks until someone reaps it by hand (browser_close_tab only reaps renderers " +
    "and returns success while the browser lives on). PROCESS-ONLY: never deletes the profile " +
    "directory, so auth state survives and the instance can be relaunched with freshProfile:false."
  ),
  arguments: z.object({
    extensionId: z
      .string()
      .optional()
      .describe("extensionId of the instance to close, as returned by browser_launch_isolated_chrome " +
               "or browser_list_attached_tabs. Either this or profileName is required."),
    profileName: z
      .string()
      .optional()
      .describe("Profile name of the instance to close (e.g. 'swap-ben'). More reliable than " +
               "extensionId for instances launched before the current mcp-server started. " +
               "Either this or extensionId is required."),
    forceProfileName: z
      .string()
      .optional()
      .describe("Required to close an instance whose profile is on the persistent allowlist. Must equal " +
               "the profile name verbatim. Persistent profiles are long-lived on purpose (e.g. auth " +
               "brokers that look idle by design); closing one is cheap to recover from but should be " +
               "deliberate. The owning session is notified."),
    caller: z
      .string()
      .optional()
      .describe("Your agent identifier, recorded in the override audit line and the owner notification."),
  }).merge(MaxTokensSchema),
});

export const StageProxyAuthTool = z.object({
  name: z.literal("browser_stage_proxy_auth"),
  description: z.literal(
    "Hand proxy credentials to a browser that is ALREADY RUNNING, so it can answer a 407 from an " +
    "authenticated proxy (e.g. a VPN lease). browser_launch_isolated_chrome does this at launch via " +
    "`proxyAuth`; this is the same handoff for a browser nobody is relaunching — notably host Chrome, " +
    "which on a deployment with UNIBROWSE_CHROMIUM_HOST set cannot be launched through this server at " +
    "all. Chrome's --proxy-server flag cannot carry a password, so the extension answering " +
    "onAuthRequired is the only path; this stages a single-use nonce and makes the extension exchange " +
    "it over the LAN. The credentials are never put on a URL, a command line, or in a log. " +
    "⚠️ The browser keeps them in chrome.storage.local, so they SURVIVE a restart of that browser: " +
    "stage once, then relaunch onto the lease. ⛔ The extension must have been reloaded on a build " +
    "dated 2026-10-23 or later — `webRequestAuthProvider` is a new manifest permission and an " +
    "extension running an older manifest cannot answer a 407 no matter what it is told."
  ),
  arguments: z.object({
    extensionId: z
      .string()
      .describe("The running browser's extensionId, as browser_list_attached_tabs reports it. The " +
               "lease is keyed to this, and the seed page adopts it, so passing a DIFFERENT id than " +
               "the browser already has would rewrite its identity."),
    proxy: z
      .string()
      .describe("The proxy these credentials are for, host:port or http://host:port. ⛔ Never with " +
               "credentials in it — a spec carrying a password is refused. Recorded with the lease so " +
               "a later stage for a different exit is distinguishable from a replay of this one."),
    proxyAuth: z
      .object({
        username: z.string().describe("Proxy username from the lease."),
        password: z.string().describe("Proxy password from the lease."),
      })
      .describe("The lease credentials. They go to the extension and nowhere else."),
    serverBase: z
      .string()
      .optional()
      .describe("http:// base URL of THIS server as the target browser can reach it, e.g. " +
               "http://192.168.1.199:9010 for a browser on the host. Defaults to the sidecar hint " +
               "(http://mcp-server:9010), which a host browser CANNOT resolve — pass this for any " +
               "browser outside the compose network. ⚠️ Whatever you pass must be in that browser's " +
               "--proxy-bypass-list, or the handoff itself hits the 407 it is meant to answer."),
    replace: z
      .boolean()
      .optional()
      .describe("Default true. Overwrite credentials the profile already holds. Set false only to " +
               "leave an existing lease alone — the extension's own default is to skip when it " +
               "already has a password, which for a live browser being moved to a new lease means " +
               "silently keeping the old one."),
  }).merge(MaxTokensSchema),
});

// ─── Watch — push events out of the browser ──────────────────────────────────
// See docs/WATCH_DESIGN.md. The predicate runs in the extension where the
// event already is, so non-matching events never cross the WebSocket.

export const WatchSourcesTool = z.object({
  name: z.literal("browser_watch_sources"),
  description: z.literal(
    "List every event source browser_watch_create can watch, with each one's execution home, permission status, rough event volume, and — most importantly — the EXACT shape the predicate will be handed. Call this before creating a watch: the predicate's argument differs per source, and guessing it is the main way a watch silently never fires."
  ),
  arguments: z.object({
    filter: z
      .string()
      .optional()
      .describe("Optional substring to filter source ids by, e.g. 'Network' or 'chrome.downloads'."),
  }),
});

export const WatchCreateTool = z.object({
  name: z.literal("browser_watch_create"),
  description: z.literal(
    "Arm a watch on a browser event source and get pushed a notification when your predicate matches — instead of polling the page. Events are FIRE-AND-FORGET: if no listener is attached when one fires, it is dropped, never queued. The watch is cleared when the tab detaches, the extension disconnects, its ttl elapses, or you delete it. Call browser_watch_sources first to see the sources and their predicate shapes."
  ),
  arguments: z.object({
    source: z
      .string()
      .describe("Source id from browser_watch_sources, e.g. 'cdp.Network.eventSourceMessageReceived'."),
    predicate: z
      .string()
      .optional()
      .describe(
        "JS arrow function deciding whether to fire, e.g. \"(e) => e.data.includes('[DONE]')\". Omit to fire on every event that passes the prefilter. Evaluated ON THE SERVER for worker-home sources (MV3's CSP forbids evaluating a string as JS in a service worker) and IN THE PAGE for dom.*/page.* sources. A predicate that throws at runtime does not fire and does not kill the watch. NOTE: admin-trust code, same boundary as a stored routine."
      ),
    prefilter: z
      .any()
      .optional()
      .describe(
        "Declarative, eval-free matcher applied IN THE EXTENSION so non-matching events never cross the WebSocket. Strongly wanted on high-volume sources (see `volume` in browser_watch_sources). Shape: {path, op, value} where op is includes|equals|notEquals|regex|startsWith|endsWith|exists|missing|gt|lt, combined with {all:[…]}, {any:[…]}, {not:{…}}. Example: {path:'request.url', op:'includes', value:'/api/chat'}. Without one, EVERY event of that source crosses the wire before your predicate is applied."
      ),
    sink: z
      .object({
        kind: z.enum(["atc", "webhook", "buffer"]).describe("Where matches are delivered."),
        to: z
          .string()
          .optional()
          .describe("atc only: recipient. Defaults to your `agent`, so events land in your own session."),
        subject: z.string().optional().describe("atc only: message subject."),
        priority: z.enum(["info", "warning", "critical"]).optional().describe("atc only."),
        url: z.string().optional().describe("webhook only: the URL to POST to."),
        headers: z.record(z.string()).optional().describe("webhook only: extra request headers."),
        maxBuffered: z.number().optional().describe("buffer only: queue depth (default 100)."),
      })
      .optional()
      .describe("Delivery target. Defaults to {kind:'atc'}, which DMs your own agent session."),
    config: z
      .record(z.any())
      .optional()
      .describe(
        "Per-source configuration for dom.*/page.* sources — e.g. {selector:'#chat'} for dom.mutation and dom.elementText, {eventName:'my-app-ready'} for page.event. The required keys are named in each source's description from browser_watch_sources."
      ),
    tabTarget: z
      .union([z.number(), z.string()])
      .optional()
      .describe("Tab id or label to scope the watch to. Omit for a browser-wide source."),
    extensionId: z
      .string()
      .optional()
      .describe("Which browser to arm in. Required when several extensions are connected."),
    agent: z
      .string()
      .optional()
      .describe("Your agent identifier. The atc sink delivers here by default — set it or events have nowhere to go."),
    options: z
      .object({
        once: z.boolean().optional().describe("Disarm after the first match."),
        ttlMs: z.number().optional().describe("Auto-disarm after this many ms."),
        maxPerMin: z
          .number()
          .optional()
          .describe("Rate cap. Exceeding 10x this in one minute trips a breaker that disarms the watch AND tells you it did."),
        coalesce: z
          .object({
            windowMs: z.number(),
            mode: z.enum(["last", "batch", "count"]),
          })
          .optional()
          .describe("Group bursts. For a streamed response you usually want the end, not every token."),
      })
      .optional(),
  }),
});

export const WatchListTool = z.object({
  name: z.literal("browser_watch_list"),
  description: z.literal(
    "List watches this server holds. `armed` is the EXTENSION's last raw answer, not the server's belief: 'unknown' means the extension has never reported, which is different from false. This report never repairs state on read."
  ),
  arguments: z.object({
    extensionId: z.string().optional().describe("Filter to one browser."),
    tabTarget: z.union([z.number(), z.string()]).optional().describe("Filter to one tab."),
    agent: z.string().optional().describe("Filter to watches you created."),
    refresh: z
      .boolean()
      .optional()
      .describe("Re-query the extension for actual armed state and record the answer. Off by default so listing stays side-effect-free."),
  }),
});

export const WatchDeleteTool = z.object({
  name: z.literal("browser_watch_delete"),
  description: z.literal("Delete a watch and disarm it in the extension."),
  arguments: z.object({
    watchId: z.string().describe("The watchId returned by browser_watch_create."),
    extensionId: z.string().optional().describe("Which browser holds it."),
  }),
});

export const WatchPollTool = z.object({
  name: z.literal("browser_watch_poll"),
  description: z.literal(
    "Drain events from a watch whose sink is 'buffer', blocking until one arrives or the timeout elapses. This is the 'wait until X happens' shape; use an atc or webhook sink when you want to be notified without waiting."
  ),
  arguments: z.object({
    watchId: z.string().describe("The watchId returned by browser_watch_create."),
    timeoutMs: z
      .number()
      .optional()
      .describe("How long to block (default 15000, max 120000). A timeout is an answer, not an error."),
  }),
});

// ==================== HUMAN MODE ====================
//
// Ben, #unibrowse 2026-10-23: "in human mode the unibrowse combination
// extension/ui-eye app should prevent scripted manipulation to fill out things
// and force the agents to do human like movements", and earlier the same day
// "it needs to not be in the browser that it gets solved it needs to be mouse
// and keyboard automation that's made to look realistic".
//
// Default OFF, flipped per profile — his call, same thread.

export const HumanModeTool = z.object({
  name: z.literal("browser_human_mode"),
  description: z.literal(
    "Turn human mode on or off for one profile (by extensionId), or list what is on. " +
    "While a profile is in human mode the scripted input tools are REFUSED for it — browser_click, browser_type, " +
    "browser_fill_form, browser_select_option, browser_press_key, browser_submit_form, browser_drag, browser_hover, " +
    "and browser_realistic_click/type/mouse_move (those still dispatch inside the browser, which is the thing human mode exists to stop). " +
    "browser_evaluate is refused only when the script manipulates input (.value =, .click(), dispatchEvent, execCommand, form.submit); reading the DOM is unaffected. " +
    "Use browser_human_click / browser_human_type / browser_human_scroll / browser_human_move / browser_human_key instead: those drive the real X server through xdotool, so the page sees hardware events. " +
    "⚠️ ONLY WORKS ON A chromium-host SIDECAR PROFILE — it needs that profile's Xvfb display, and OS input goes wherever the pointer is, so the target tab must be the ACTIVE one in its window. " +
    "⛔ The evaluate check is pattern-based: it is a guard rail that makes the scripted path something you have to deliberately defeat, NOT a sandbox. Do not describe it as one."
  ),
  arguments: z.object({
    enable: z.boolean().optional().describe("true to turn human mode on for this profile, false to turn it off. Omit with list:true to just read the state."),
    extensionId: z.string().optional().describe("The profile's extension id, e.g. ext_caf9ec42-… Required unless list:true."),
    list: z.boolean().optional().describe("Return which profiles are currently in human mode and change nothing."),
  }).merge(MaxTokensSchema),
});

const HumanTargetSchema = z.object({
  selector: z.string().optional().describe("CSS selector of the element to act on. Its on-screen centre is computed and the pointer travels there. Either this or x/y."),
  x: z.number().optional().describe("Viewport X in CSS pixels, if you are not using a selector."),
  y: z.number().optional().describe("Viewport Y in CSS pixels, if you are not using a selector."),
});

export const HumanClickTool = z.object({
  name: z.literal("browser_human_click"),
  description: z.literal(
    "Click by moving the real pointer there and pressing a real button, through the X server (xdotool/XTEST) rather than CDP. " +
    "The page sees isTrusted:true events preceded by genuine pointer travel: a sigma-lognormal velocity profile, one ballistic stroke plus up to two corrections, hand drift, 8-12Hz tremor, and a press dwell. " +
    "Pass `selector` and the element's rect and width are read for you (a narrow target is approached more slowly — Fitts's law). " +
    "⚠️ The tab is switched to ACTIVE first, because OS-level input lands wherever the pointer is, not in whatever tab you named. " +
    "⛔ Requires a chromium-host sidecar profile; there is no display to drive otherwise."
  ),
  arguments: HumanTargetSchema.extend({
    button: z.number().optional().describe("1 left, 2 middle, 3 right (default: 1)"),
    width: z.number().optional().describe("Target width in px for the Fitts timing. Derived from the selector's rect when you pass one."),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const HumanMoveTool = z.object({
  name: z.literal("browser_human_move"),
  description: z.literal("Move the real pointer to an element or point without clicking — for hover menus, and for arriving somewhere before deciding. Same motion model as browser_human_click."),
  arguments: HumanTargetSchema.extend({
    width: z.number().optional().describe("Target width in px for the Fitts timing."),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const HumanTypeTool = z.object({
  name: z.literal("browser_human_type"),
  description: z.literal(
    "Type into whatever currently has focus, as real X key events, with per-key intervals drawn from a lognormal around ~52wpm plus pauses at word and sentence boundaries. " +
    "⭐ Pass `selector` to human-click the field first, which is usually what you want — typing goes to the focused element and nothing else. " +
    "⚠️ A few characters per paragraph are MISTYPED and then corrected with backspace, because a page that scores typing sees a clean run as a machine. " +
    "⛔ Pass `sensitive: true` for a password, a card number, an amount, an address or an order quantity: a corrected typo is a real wrong character while it exists, and a field that is read before you finish gets the wrong value."
  ),
  arguments: z.object({
    text: z.string().describe("Text to type"),
    selector: z.string().optional().describe("Optional: human-click this element first to focus it."),
    pressEnter: z.boolean().optional().describe("Press Return after typing (default: false)"),
    sensitive: z.boolean().optional().describe("⛔ Type clean, with no typos to correct. Use for credentials, card numbers, amounts, addresses and quantities (default: false)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const HumanDragTool = z.object({
  name: z.literal("browser_human_drag"),
  description: z.literal(
    "Drag with the real pointer through the X server: travel to the grab point, press and hold, carry the load, then release. " +
    "⚠️ A dragged hand is not a moving hand — the carry runs ~1.45x slower than the same reach made free, with tremor damped to ~0.55x, because the arm is loaded. That ratio is the tell a slider or a map pan is scored on. " +
    "Pass `selector`/`x`,`y` for the grab point and `toSelector`/`toX`,`toY` for the drop. " +
    "⛔ Requires a chromium-host sidecar profile; there is no display to drive otherwise."
  ),
  arguments: HumanTargetSchema.extend({
    toSelector: z.string().optional().describe("CSS selector of the drop target. Either this or toX/toY."),
    toX: z.number().optional().describe("Viewport X of the drop point in CSS pixels."),
    toY: z.number().optional().describe("Viewport Y of the drop point in CSS pixels."),
    width: z.number().optional().describe("Grab-handle width in px for the Fitts timing of the approach. Derived from the selector's rect when you pass one."),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const HumanScrollTool = z.object({
  name: z.literal("browser_human_scroll"),
  description: z.literal("Scroll with real wheel events, in the bursts of a few notches a hand produces rather than one smooth sweep. Negative is down, positive is up."),
  arguments: z.object({
    notches: z.number().describe("Wheel notches; negative scrolls down (default: -3)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

export const HumanKeyTool = z.object({
  name: z.literal("browser_human_key"),
  description: z.literal("Press a key as a real X key event, by X keysym — Return, Tab, Escape, ctrl+a, shift+Tab, Down. Use this rather than browser_press_key in human mode."),
  arguments: z.object({
    key: z.string().describe("X keysym or combination, e.g. 'Return', 'Tab', 'ctrl+a', 'shift+Tab'"),
    repeat: z.number().optional().describe("How many times (default: 1)"),
  }).merge(TabTargetSchema).merge(MaxTokensSchema),
});

// ⭐ "Solve on phone" — Ben, #unibrowse-slipway 2026-11-04. See src/tools/phone-solve.ts.
export const SolveOnPhoneTool = z.object({
  name: z.literal("browser_solve_on_phone"),
  description: z.literal(
    "Hand a captcha / challenge to Ben's phone in a SEALED Slipway container: copies the source tab's URL, " +
    "user agent, cookies and localStorage/sessionStorage into a fresh phone browser process (own cookie jar, " +
    "own VPN, joins this server as its own extension), and notifies Ben. He solves it natively — no relay lag. " +
    "Returns at once; you get an ATC DM starting [slipway-solved] when a captcha answer appears or he taps Done, " +
    "then call browser_finish_phone_solve. ⭐ Prefer this over browser_request_captcha_solve for anything Ben " +
    "must solve. ⚠️ The SESSION moves, not the live page: the page reloads on the phone. ⚠️ Pass `proxy` = the " +
    "vpn-proxy exit your source browser uses, so a Cloudflare clearance matches your IP; the exits only answer " +
    "on home Wi-Fi, and off it the container says so and uses his normal IP."
  ),
  arguments: z.object({
    extensionId: z.string().describe("The SOURCE browser — the one stuck on the captcha."),
    tabTarget: z.union([z.number(), z.string()]).optional().describe("The source tab (label or id)."),
    request: z.string().describe("What Ben should do, in a few words, e.g. 'Tick the captcha on the Etsy signup'."),
    agent: z.string().describe("Your seat id — the [slipway-solved] DM goes here."),
    proxy: z.string().optional().describe("VPN exit URL your source browser egresses through (from `vpn-proxy lease`). Omit for his home IP."),
    phoneExtensionId: z.string().optional().describe("Slipway's main peer. Defaults to the connected browser with profile 'slipway-phone'."),
  }).merge(MaxTokensSchema),
});

export const RequestReviewTool = z.object({
  name: z.literal("browser_request_review"),
  description: z.literal(
    "Ask Ben to REVIEW a page on his phone (Slipway) and get his annotations back. Opens the URL (in a sealed " +
    "container by default; shared:true uses his signed-in profile), puts a review bar on the page — freehand Draw, " +
    "quick marks Overflow / Spacing / Color / Align, and Comment (tap any element, type a note) — and notifies him. " +
    "Returns at once. When he taps Send on the bar you get an ATC DM starting [slipway-review] listing every mark " +
    "(type, comment, CSS selector, page rect in CSS px, viewport, scrollY) and a marks.json path, sent the moment " +
    "he taps. A viewport screenshot (what he was looking at, marks drawn) follows in a second short DM; fullPage:true " +
    "captures the whole page instead (slow, and useless on infinite scroll). Do NOT call twice for the same page: each call notifies him again. " +
    "collect:true (with the extensionId + tabTarget this returned) sends you whatever is marked so far."
  ),
  arguments: z.object({
    url: z.string().optional().describe("Page to review. Optional only with an existing extensionId + tabTarget."),
    request: z.string().describe("What Ben should look at, in a few words, e.g. 'Heritage landing page on mobile — layout and color'."),
    agent: z.string().describe("Your seat id. The [slipway-review] DM goes here."),
    shared: z.boolean().optional().describe("Open in Ben's own signed-in phone profile instead of a sealed container (only for pages that need his login)."),
    extensionId: z.string().optional().describe("Reuse an existing phone tab: its extensionId (container or phone)."),
    tabTarget: z.union([z.number(), z.string()]).optional().describe("Reuse an existing phone tab: its label or id."),
    collect: z.boolean().optional().describe("Send the marks on that tab now (after a server restart, or if he tapped the native Done)."),
    timeoutMinutes: z.number().optional().describe("Stop waiting after this many minutes and send what is marked (default 180)."),
    fullPage: z.boolean().optional().describe("Follow up with a full-page screenshot instead of the viewport one. Default false: slow on long pages, never ends on infinite scroll."),
    phoneExtensionId: z.string().optional().describe("Slipway's main peer. Defaults to the connected browser with profile 'slipway-phone'."),
  }).merge(MaxTokensSchema),
});

export const FinishPhoneSolveTool = z.object({
  name: z.literal("browser_finish_phone_solve"),
  description: z.literal(
    "Carry a phone solve back to the source tab, then wipe and close the container. Reads the captcha answer " +
    "(reCAPTCHA / hCaptcha / Turnstile response) and the container's cookies, writes changed cookies (e.g. " +
    "cf_clearance) into the source browser, fills the answer into the source page's response fields and calls the " +
    "widget's data-callback. Values never enter your context — you get names and lengths. Then submit the source " +
    "form yourself. ⚠️ A captcha answer expires (~2 min for reCAPTCHA), so call this as soon as the DM arrives."
  ),
  arguments: z.object({
    containerExtensionId: z.string().describe("From browser_solve_on_phone / the [slipway-solved] DM."),
    apply: z.boolean().optional().describe("Write the result into the source tab (default true)."),
    close: z.boolean().optional().describe("Wipe and close the container afterwards (default true)."),
  }).merge(MaxTokensSchema),
});
