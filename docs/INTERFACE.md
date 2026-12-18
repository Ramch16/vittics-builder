# Vittics Builder interface

Home should answer three questions in order. What can I build? What needs my decision? What changed while I was away?

- Use one primary action per group. Keep routine project actions visible and put occasional tools in More actions. Keep destructive actions last and confirm them.
- Use the signed-in role and workspace configuration. Explain what automation can approve and where a person must intervene.
- Show reported tokens as integers. Label spending as estimated, preserve small amounts, and keep cached usage separate from additional usage. Project bars compare token counts to the largest project.
- Use the shared theme variables for surfaces, text, focus and status. Pair each status color with a label. Keep icons decorative when a label already exists.
- Keep navigation names searchable. Support keyboard activation, Escape and focus return. At narrow widths the menu owns focus until dismissed.
- Keep live refreshes from replacing unchanged controls. Escape workspace data before inserting it in HTML.

## Release checks

Use a temporary workspace with mock data. Check empty and populated Home, project controls, Costs and Tickets in both themes. At 390, 900 and 1440 pixels check long names, menu access, visible focus and document overflow. Search for a project and a page using Command or Control plus K. Open a usage breakdown across a refresh. Exercise an action from More actions.

Run the dashboard dialog, integration, company OS and manual approval Python tests and the Node dashboard polling suite. Before shipping, check the packaged desktop webview, keyboard-only navigation, screen reader output and browser zoom at 200%.
