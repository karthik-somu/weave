# Third-party software in this folder

weave's own code is MIT-licensed. This folder holds one outside file, used unmodified, that the dashboard inlines so it can draw diagrams with no network (ADR-0012). Agents: don't open these files. They are large and hold no weave logic.

| File | What it is | Version | Licence | Source |
|---|---|---|---|---|
| `viz-global.js` | Viz.js: Graphviz compiled to WebAssembly, with a JavaScript wrapper | 3.32.0 (`@viz-js/viz` on npm), sha256 `b38fbaae1712eb5bf52e3e34da8f85d0b8cedff55f81bd4e2905f8e1ec77eb96` | MIT ([licenses/viz-js-MIT.txt](licenses/viz-js-MIT.txt)) | https://github.com/mdaines/viz-js |
| (inside `viz-global.js`) | Graphviz, in object code form | as built into Viz.js 3.32.0 | Eclipse Public License 2.0 ([licenses/graphviz-EPL-2.0.txt](licenses/graphviz-EPL-2.0.txt)) | Source code: https://gitlab.com/graphviz/graphviz |
| (inside `viz-global.js`) | Expat XML parser, in object code form | as built into Viz.js 3.32.0 | MIT ([licenses/expat-MIT.txt](licenses/expat-MIT.txt)) | https://github.com/libexpat/libexpat |

Graphviz is distributed here unmodified, in object code form, under the EPL-2.0. Its source code is available from the address above. Nothing in weave modifies or links Graphviz beyond loading this file in the browser.

To update: download the `@viz-js/viz` tarball from npm, copy `dist/viz-global.js` here, record the new version and sha256 above, and re-check the three licences.
