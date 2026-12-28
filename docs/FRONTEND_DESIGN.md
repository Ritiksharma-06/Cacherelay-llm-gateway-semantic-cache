# Console design system

The signed-out education and authenticated engineering console share a
React shell. The [access matrix](FRONTEND_STATUS.md#public-explorer-and-live-console)
defines which views work without the gateway and which require tenant grants.
Production deployment evidence is local loopback HTTPS through Phase 7A.6.3.

## Layout and hierarchy

Dark first, with an explicit light switch. Use a fixed left rail (248 px expanded, 76 px collapsed) and a 64 px top bar. Keep navigation grouped by task. Highlight the current route with a tinted blue surface, icon and accessible current-page state. The header carries navigation controls, breadcrumb and theme. Keep the page title, short purpose and primary action together. Center the workspace up to 1280 px. Use 32–40 px desktop gutters, 24 px tablet and 16 px mobile.

At 1024 px and up allow rail collapse. Below that use a modal navigation drawer with Escape, backdrop dismissal and focus return. Collapse multi-column checks and tools on phones. Keep long text wrappable and reserve horizontal scrolling for labeled data regions. Preserve reading and tab order. Hide decorative art before it competes with text.

## Tokens

| Role | Dark | Light |
| --- | --- | --- |
| Canvas / panel | #0b0e14 / #111620 | #f5f7fb / #ffffff |
| Raised / divider | #192130 / #263041 | #edf2f9 / #dce3ed |
| Text / secondary | #f1f5fb / #9daec5 | #162238 / #50627b |
| Accent / success | #80baff / #56d9aa | #185eb9 / #08734e |
| Warning / failure | #f8c56a / #ff919b | #875100 / #b42338 |

Use locally bundled Inter with system sans fallback. Use system monospace for endpoints, IDs and code. Use tabular digits for comparisons. Titles 26–30 px semibold, section headings 18–20 px, body 14–16 px and secondary labels 12–13 px. Reserve tracked uppercase for small group labels. Use a 4 px spacing scale, 8 px control radii, 12–16 px panel radii, subtle 1 px boundaries and little shadow. A decorative line illustration can identify the gateway but must never encode status.

## Interaction conventions

The default signed-out Overview introduces the gateway and offers **Explore
Architecture** and **Connect to Gateway**. Health checks start on an explicit
live visit. Preserve the requested page during authentication and leave
generation under the visitor’s control.

The explorer uses native buttons and an SVG overlay in the existing React
shell. A fixed
topology with two layouts keeps keyboard order independent of connector
geometry. Use five columns on wide canvases and three below 680 px. The
legend separates request paths, skipped work and side effects. Step text
and the current marker must remain usable without animation. Component
details disclose implementation, trade-offs, failure modes and sources.
Keep educational timelines local and historical evidence explicitly labeled.

- Use native buttons for actions, links for navigation, consistent outline focus and named icon controls. Use at least 40 px hit areas, aim for 44 on touch, 4.5:1 normal text and 3:1 large text and focus contrast. Respect reduced motion. Keep accessible text in collapsed navigation.
- Cards have one clear heading and purpose. Use icons plus words for status. Loading means checking, unknown means unavailable, zero is measured. Offer a retry after errors. Keep checks independent. Describe unavailable data and give visitors a path back or a way to connect.
- Label data origin at point of use. Live data needs sample time and scope. Historical results need campaign and configuration. Mark fake output, educational examples and simulations explicitly. Never use decorative charts as placeholders.
- Forms need persistent labels, help and inline errors linked to inputs. Confirm mutations with scope. Tables need headers, units, empty states and bounded pagination. Charts need visible legends, units, keyboard access and tabular alternatives. Keep tooltips supplementary.

Keep Architecture Explorer playback and Engineering Deep Dive local.
Label historical results and conceptual simulations at point of use.
Live charts show the time and scope of their capped accounting samples.
Provider Health shows observed activity. The Inspector labels stages only
when supported by response or accounting records. Use accessible focus,
reduced motion and labeled scroll regions in these views. The existing
Chrome and axe matrix establishes tested coverage. Cross-browser and
comprehensive screen reader behavior remain unverified.
