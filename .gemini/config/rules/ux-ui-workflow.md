---
trigger: model_decision
description: "Tiered UX/UI design workflow for web responsive and native mobile apps (Flutter, React Native, SwiftUI, Jetpack Compose); read this file before designing, building, reviewing, or polishing any user interface."
---

# UX/UI Design Workflow (Desktop & Mobile)

Apply this workflow for responsive web and native mobile UI tasks (React Native/Expo, Kotlin/Compose, Flutter, SwiftUI, etc.). Skip for pure backend, infrastructure, or non-visual work.

## Select the Lightest Sufficient Tier (Token Discipline)

Default to the lightest tier that fits the request — do **not** run heavy skills on routine edits:

1. **Light (Default — tweaks, bugfixes, or screens following an existing design system)**:
   - Apply the **Desktop & Mobile Guardrails** below and preserve existing design tokens.
   - Skip both `ui-ux-pro-max` and `impeccable`.
   - Run targeted visual verification only when layout or rendering is uncertain.
2. **Standard (New screen, flow, or feature from scratch)**:
   - Load `ui-ux-pro-max` (`scripts/search.py`) to establish tokens, palette, typography, and stack rules (`--stack react-native`, `--stack jetpack-compose`, `--stack flutter`, `--stack swiftui`, or web).
   - Apply guardrails and run visual verification (MCP or screenshot).
   - **Do not** load `impeccable` unless requested.
3. **Deep (Opt-in — explicit critique/audit/polish request, or full visual redesign)**:
   - Load `impeccable` only when the user explicitly asks to audit, critique, polish, or elevate the UI, or when doing a full visual redesign.
   - Optionally use `image-generator` for visual exploration, editorial mockups, or bespoke illustrations/empty-state artwork.

## Desktop & Mobile Guardrails (All Tiers)

- **Hierarchy & Restraint**: Clear focal point, deliberate whitespace, and consistent surface elevation. Avoid generic defaults (nested cards inside cards, unmotivated gradients, cramped layouts). Never use raw emojis as UI icons; use a consistent vector/SVG or native icon family.
- **Accessibility**: Minimum 4.5:1 text contrast (3:1 for large text/UI controls), visible focus states and keyboard navigation on desktop/web, semantic labels/roles for screen readers.
- **Mobile & Touch Ergonomics**: Minimum 44x44 pt/dp/px touch targets with adequate spacing; respect native safe areas (notches, dynamic islands, home indicators, system bars) and platform navigation idioms.
- **Complete States**: Cover loading, empty, error, and edge-case states (long text, small viewports, light/dark themes) rather than only the happy path.

## Visual Verification (MCPs & Screenshots)

Choose the verification path based on the target platform:
- **Web / Responsive**: Use `chrome-devtools` MCP (Brave) to inspect desktop and mobile viewports, console/network errors, and screenshots.
- **Native Mobile (React Native/Expo, Kotlin/Compose, Android/iOS)**: Use `mobile-mcp` (via `adb` / emulator or device) to inspect the accessibility tree, navigate flows, and verify layout and touch targets.
- **Alternative / Experimental Stacks (e.g., Avalonia/C#, native desktop toolkits)**: Do not expect a live UI MCP. Inspect user-provided screenshots directly (`read_file`) and refine from visual evidence.
- If the expected MCP or screenshot is unavailable, explicitly note that runtime visual verification was not executed.
