/** @odoo-module **/
/**
 * AI Accounting — Confidence Widget
 * A lightweight OWL widget that renders the per-field confidence panel
 * on the vendor bill form (shown when ai_import_id is set).
 * The panel is computed server-side as HTML (confidence_html field);
 * this JS is only needed for interactive badge hover tooltips.
 */

import { registry } from "@web/core/registry";

// The confidence panel is rendered via the server-computed `confidence_html`
// Html field, so no OWL component is strictly needed for Phase 1.
// This file registers a placeholder so the asset bundle loads cleanly.
// An enhanced interactive widget can be registered here in Phase 2.

console.debug("[AI Accounting] Confidence widget module loaded.");
