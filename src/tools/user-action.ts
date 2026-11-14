import { zodToJsonSchema } from "zod-to-json-schema";

import { RequestUserActionTool } from "@/types/tool-schemas";
import { textResponse, errorResponse } from "@/utils/response-helpers";

import type { Tool, ToolFactory } from "./tool";

/**
 * Request the user to perform an action in the browser
 * Shows a notification and overlay with instructions. User can complete or reject the
 * request. Captures all interactions from request to completion via the background log.
 * More flexible than requestDemonstration - use this for both learning workflows and
 * getting user assistance. Returns grouped interactions by type with timestamps and details.
 */
export const requestUserAction: ToolFactory = (snapshot) => ({
  schema: {
    name: RequestUserActionTool.shape.name.value,
    description: RequestUserActionTool.shape.description.value,
    inputSchema: zodToJsonSchema(RequestUserActionTool.shape.arguments),
  },
  handle: async (context, params) => {
    const { max_tokens } = params || {};
    try {
      await context.ensureAttachedFromParams(params);
      const { request, timeout } = RequestUserActionTool.shape.arguments.parse(params);

      // Calculate WebSocket timeout: use user's timeout if specified, otherwise 5 minutes default
      const wsTimeoutMs = timeout ? timeout * 1000 : 300000; // 5 minutes default

      // Send request to browser and wait for user response
      // Route explicitly — see the note in custom.ts::getConsoleLogs.
      const result = await context.sendSocketMessage(
        "browser_request_user_action",
        { request },
        {
          timeoutMs: wsTimeoutMs,
          extensionId: params?.extensionId,
          tabTarget: params?.tabTarget,
        }
      );

      // Format the result
      const interactions = result.interactions || [];
      const status = result.status; // 'completed', 'rejected', 'timeout'
      const feedback = result.feedback;

    // Slipway phone peers can't block for in-band completion: they stamp the tab
    // pending, notify Ben, and return without timestamps. Completion arrives
    // out-of-band as a `[slipway-done]` ATC DM to the [[from:<seat>]] seat.
    if (!status && result.startTime == null) {
      return textResponse(
        `# User Action Request\n\n**Request**: ${request}\n**Status**: handed off (asynchronous peer)\n\n` +
          `The tab is stamped pending and Ben has been notified. Do NOT retry; each call re-notifies him. ` +
          `Completion arrives as a \`[slipway-done]\` ATC DM to the seat named by the \`[[from:<seat>]]\` token in the request (default: unibrowse).\n\n` +
          `Peer response: ${JSON.stringify(result).slice(0, 300)}\n`,
        max_tokens
      );
    }

    const iso = (t: any) => {
      const d = new Date(t);
      return isNaN(d.getTime()) ? "n/a" : d.toISOString();
    };
    let summary = `# User Action Request\n\n`;
    summary += `**Request**: ${request}\n`;
    summary += `**Status**: ${status}\n`;
    summary += `**Duration**: ${typeof result.duration === "number" ? (result.duration / 1000).toFixed(1) + "s" : "n/a"}\n`;
    summary += `**Start Time**: ${iso(result.startTime)}\n`;
    summary += `**End Time**: ${iso(result.endTime)}\n`;

    if (feedback) {
      summary += `**User Feedback**: ${feedback}\n`;
    }
    summary += `\n`;

    if (status === 'rejected') {
      summary += `The user rejected this request.\n`;
      if (feedback) {
        summary += `\n**Reason provided**: ${feedback}\n`;
      }
    } else if (status === 'timeout') {
      summary += `The request timed out after ${timeout || 300}s.\n`;
    } else {
      summary += `## Interactions Captured (${interactions.length})\n\n`;

      if (interactions.length === 0) {
        summary += `No interactions were captured during this period.\n`;
      } else {
        // Group interactions by type for better readability
        const grouped = interactions.reduce((acc, interaction) => {
          const type = interaction.type;
          if (!acc[type]) acc[type] = [];
          acc[type].push(interaction);
          return acc;
        }, {});

        for (const [type, items] of Object.entries(grouped)) {
          summary += `### ${type} (${items.length})\n`;
          for (const interaction of items.slice(0, 10)) { // Show first 10 of each type
            const time = iso(interaction.timestamp).split('T')[1]?.slice(0, -1) ?? 'n/a';
            summary += `- **${time}** `;

            if (interaction.selector) {
              summary += `\`${interaction.selector}\` `;
            }
            if (interaction.element?.tagName) {
              summary += `<${interaction.element.tagName}> `;
            }
            if (interaction.element?.text) {
              summary += `"${interaction.element.text.slice(0, 50)}" `;
            }
            if (interaction.key) {
              summary += `Key: ${interaction.key} `;
            }
            if (interaction.value) {
              summary += `Value: "${interaction.value.slice(0, 50)}" `;
            }
            if (interaction.url) {
              summary += `URL: ${interaction.url} `;
            }
            summary += `\n`;
          }
          if (items.length > 10) {
            summary += `... and ${items.length - 10} more ${type} interactions\n`;
          }
          summary += `\n`;
          }
        }
      }

      return textResponse(summary, max_tokens);
    } catch (error) {
      const { max_tokens } = params || {};
      return errorResponse(`Failed to request user action: ${error.message}`, false, error, max_tokens);
    }
  },
});
