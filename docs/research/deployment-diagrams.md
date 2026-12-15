# Deployment pictures next to the Weave map

The question: how to show where a project runs (environments, hosts, containers, clusters, data stores, network paths, and which Component runs where) next to the Weave map, and how to give Components a Type (code, infra, data, doc, business; called Kind while researching) with distinct shapes. Options: (a) a separate picture in the same dashboard page, (b) a separate browser window, (c) a Lens with "runs on" links only, (d) one mixed canvas. Terms as in `GLOSSARY.md`. Current visual rules: `docs/adr/0012-lenses-drawn-by-a-vendored-renderer-in-the-browser.md`.

Read 2026-12-15. Primary sources only. Where the owner's page could not be read, the note says so and makes no claim from secondary write-ups.

## 1. C4 model and Structurizr

### C4 deployment diagrams

- A deployment diagram shows how instances of software systems and containers from the static model are placed on infrastructure in one deployment environment, such as production, staging or development. It is based on the UML deployment diagram (https://c4model.com/diagrams/deployment).
- A deployment node is where an instance runs: a physical server, a VM, IaaS or PaaS, a Docker container, or an execution environment such as a database server. Deployment nodes can be nested (https://c4model.com/diagrams/deployment).
- Infrastructure nodes (DNS, load balancers, firewalls) are optional supporting elements (https://c4model.com/diagrams/deployment).
- Scope: one or more software systems in **one** deployment environment (https://c4model.com/diagrams/deployment).
- Cloud vendor icons are allowed, but each must appear in the key (https://c4model.com/diagrams/deployment).
- Deployment is not part of the four core static diagrams; it is listed with the supporting diagrams, with system landscape and dynamic (https://c4model.com/diagrams).
- The container diagram leaves out clustering, load balancers, replication and failover, because these change from one environment to the next. It points to separate deployment diagrams, one per environment (https://c4model.com/diagrams/container).
- A C4 container is a runtime boundary, not a Docker container. Deployment is a separate concern: the same container may share a server in development and get its own in production, and is still one container (https://c4model.com/abstractions/container).
- Deployment diagrams can be generated from infrastructure as code such as Terraform or CloudFormation, or from cloud configuration (https://c4model.com/diagrams/faq).

### C4 dynamic diagrams and relationship labels

- A dynamic diagram shows how elements of the static model work together at runtime for one feature, story or use case. Interactions are numbered in order. It can be drawn as a collaboration layout or as a sequence diagram (https://c4model.com/diagrams/dynamic).
- C4 does not recommend dynamic diagrams in general. Use them sparingly, for interesting or recurring patterns or complex interactions (https://c4model.com/diagrams/dynamic).
- A line can show a dependency or a data flow; C4 leaves the choice to you. The label must match the arrow's direction (https://c4model.com/diagrams/faq).
- Explicit labels are better. The FAQ prefers a label like "sends customer update events to" over just the event name (https://c4model.com/diagrams/faq).
- Each line is one relationship in one direction, with a specific label. Avoid vague labels such as "Uses". Lines between containers should name the technology or protocol (https://c4model.com/diagrams/notation).

### C4 notation

- C4 prescribes no notation. Every diagram needs a title that names its type and scope, and a key that explains shapes, colours, borders, line types and arrowheads (https://c4model.com/diagrams/notation).
- Every element states its type (Person, Software System, Container or Component). Containers and components state a technology (https://c4model.com/diagrams/notation).
- Colour is not fixed. Use it consistently within and across diagrams, and allow for black-and-white printing and colour blindness (https://c4model.com/diagrams/notation).

### External systems in C4

- A system context diagram puts your system in the middle, with its users and the systems it talks to around it. External systems are outside your boundary; you don't own or manage them (https://c4model.com/diagrams/system-context).
- A software system is something one team builds, owns and is responsible for, and can see inside (https://c4model.com/abstractions/software-system).
- The deployment page does not say how external systems appear on a deployment diagram. Silent.

### Structurizr: one model, many views

- A Structurizr DSL workspace has a `model` block (elements and relationships) and a sibling `views` block (views, styles, themes) (https://docs.structurizr.com/dsl/language).
- `deploymentEnvironment` names an environment (development, staging, live). It holds deployment nodes, infrastructure nodes, instances and deployment groups (https://docs.structurizr.com/dsl/language).
- `deploymentNode` can nest inside another and can set an `instances` count (https://docs.structurizr.com/dsl/language).
- `containerInstance <id>` places an instance of a container from the model on its parent node; the identifier must name a container. `softwareSystemInstance` does the same for a software system (https://docs.structurizr.com/dsl/language, https://docs.structurizr.com/dsl/cookbook/deployment-view/).
- A `deployment` view takes exactly one environment, so several environments mean several views (https://docs.structurizr.com/dsl/language).
- Links between instances are copied from the links between their containers. This can draw unwanted cross-links (an API on server 1 talking to a database on server 2). Deployment groups limit which instances get linked (https://docs.structurizr.com/dsl/cookbook/deployment-groups/).
- By default the DSL also adds implied relationships up the hierarchy (person to container implies person to system); this can be turned off (https://docs.structurizr.com/dsl/cookbook/implied-relationships/).
- Navigation in the viewer: double-click an element to zoom into its next diagram; an element URL can point at another diagram in the same workspace; arrow keys step between diagrams, `b` goes back, a navigator shows diagrams above, beside and below; tags and perspectives filter the current diagram (https://docs.structurizr.com/server/diagrams/viewer).

## 2. arc42 (section 7, deployment view)

- Section 7 describes the infrastructure that runs the system (environments, computers, channels, network topology) and maps the software building blocks onto it (https://docs.arc42.org/section-7/).
- Section 3.2 shows the infrastructure as one black box; section 7 opens it up (https://docs.arc42.org/section-7/).
- UML deployment diagrams are suggested, nested for complex infrastructure. Each level should say how building blocks map to infrastructure; a table is named as a lean option (https://docs.arc42.org/section-7/).
- Document every relevant environment (development, test, production). For different deployments, copy the section once per environment (https://docs.arc42.org/section-7/).
- Two levels: 7.1 overview, 7.2 inside selected level-1 elements (https://docs.arc42.org/section-7/).
- From the software side, show only the infrastructure needed to show where building blocks run (https://docs.arc42.org/section-7/).
- The page does not spell out the relation to the building block view (section 5) beyond this mapping.

## 3. Kruchten 4+1 and ISO/IEC/IEEE 42010

### 4+1 (IEEE Software 12(6), Nov 1995, pp. 42-50)

Read from the author's copy at https://www.cs.ubc.ca/~gregor/teaching/papers/4+1view-architecture.pdf.

- Four views: logical (the object model), process (concurrency), development (how the software is organised for building), physical (mapping the software onto hardware). Each has its own notation and audience.
- The physical view is driven mostly by non-functional needs: availability, reliability, performance, scalability. The author expects several physical configurations (development, test, sites, customers), so the mapping should be flexible and touch the source code as little as possible.
- Physical blueprints get messy in large systems, so they come in several forms, with or without the mapping from the process view.
- The views are not independent. Elements of one view connect to elements of another through design rules. Process elements map onto physical nodes in various configurations.
- The "+1" is a small set of scenarios. They are redundant with the other views but tie them together: they help find the elements during design and later validate and illustrate the design.
- Views that add nothing can be dropped, for example the physical view when there is only one processor.

### ISO/IEC/IEEE 42010

From the standard's own site (http://www.iso-architecture.org/42010/cm/); the standard text itself is paywalled and was not read.

- A viewpoint is a set of conventions for building and reading one kind of view. Deployment is one of the listed example viewpoints.
- A view expresses the architecture for some stakeholders' concerns, following its viewpoint. In the 2011 edition it is made of models; the 2022 edition renames these "view components".
- Correspondences record relations between elements, within or between descriptions (for example refinement, traceability, dependency). Correspondence rules enforce them.
- The 2022 edition adds stakeholder perspectives and architecture aspects.

## 4. Cloud vendor guidance

| Vendor | What the owner's page says | What it doesn't say |
|---|---|---|
| AWS | Icons are for architecture diagrams; use current icons, not old third-party sets; packages ship quarterly (https://aws.amazon.com/architecture/icons/). AWS's networking guide: keep official icon colours, extra colours from the AWS palette, solid lines for primary links and containers, dashed for secondary, open arrowheads (https://aws.github.io/aws-networking-best-practices/community/conventions/). | Group nesting rules (AWS Cloud, Region, AZ, VPC, subnet) live in the icon package's slide deck, which was not downloaded. Not confirmed here. |
| Azure | Icon do's and don'ts: put the product name near the icon; don't crop, flip, rotate or reshape (https://learn.microsoft.com/en-us/azure/architecture/icons/). Well-Architected diagram practice: arrows always, one direction, from caller to dependency; two flows rather than a double arrow; legend for line or border meanings; never rely on colour alone, pair it with pattern; "layer, don't overload"; draw a PaaS service inside a subnet only if it really is there (https://learn.microsoft.com/en-us/azure/well-architected/architect-role/design-diagrams). | No fixed nesting order for subscription, resource group, region, VNet, subnet. |
| Google Cloud | The reference architecture text nests region, then VPC and subnet, then three zones holding each tier; a dual-region bucket sits outside the zones (https://docs.cloud.google.com/architecture/regional-deployment-compute-engine). | The icons page (https://cloud.google.com/icons) did not render as text; its grouping and colour rules were not read. |

The Azure guide also lists a deployment diagram as its own type: how infrastructure, bought software and custom code land in the hosting environment, mapping software onto the infrastructure that hosts it. It sits beside separate context, container, data-flow, sequence, network and flowchart diagrams, and it says to pick a small set of purposeful diagrams (https://learn.microsoft.com/en-us/azure/well-architected/architect-role/design-diagrams).

## 5. Tools

| Tool | Separate view or same canvas | Links deployment to logical parts | Readability |
|---|---|---|---|
| Structurizr | Separate `deployment` view per environment, same model (https://docs.structurizr.com/dsl/language). | `containerInstance` refers to the container by id; links copied from the model (https://docs.structurizr.com/dsl/cookbook/deployment-groups/). | Deployment groups cut unwanted links; double-click and element URLs move between views; tag and perspective filters (https://docs.structurizr.com/server/diagrams/viewer). |
| IcePanel | Same diagram. No deployment diagram type; "Groups" (bounding boxes, nestable, e.g. cloud region) and tag groups (e.g. Deployment) overlay deployment on the C4 diagram "without duplicating" it (https://docs.icepanel.io/llms-full.txt, sections Groups, Tags). | Objects are assigned to groups; the grouping is stored in the model (same source). | Groups auto-size; tags filter; Flows step through a scenario over the same diagram; share links keep zoom, selection and tag group (same source). |
| Cloudcraft (Datadog) | Infrastructure only, from a live AWS or Azure account. | None found: the presets page mentions no link to applications (https://docs.datadoghq.com/cloudcraft/getting-started/group-by-presets/). | Group by region, VPC, subnet, security group; presets (Infrastructure, Network, Security) drop minor resources (same source). |
| Brainboard | Canvas that generates Terraform. Project > environment > architecture, one state file per architecture; promoting to another environment is a clone (https://docs.brainboard.co/cloud-architectures/cloud-architecture). | None: nodes are cloud resources. | Container nodes (VPC, VNet) hold resources; icon-only nodes are drawing aids (same source). |
| `terraform graph` | Infrastructure only, DOT output. | None: nodes are `resource` and `data` blocks (https://developer.hashicorp.com/terraform/cli/commands/graph). | Default graph is simplified to dependency order; `-type` adds Terraform's own internals (same source). |
| Inframap (Cycloid) | Infrastructure only, one graph per provider, from state or HCL. | None. | Keeps the main resources and drops unconnected ones; AWS best supported (https://github.com/cycloidio/inframap). |

Microsoft's Threat Modeling Tool keeps several diagrams in one file as tabs, "similar to new tabs in Excel" (https://learn.microsoft.com/en-us/azure/security/develop/threat-modeling-tool-feature-overview).

## 6. Business and process work

- **BPMN 2.0.2** is an OMG standard (https://www.omg.org/spec/BPMN/). The spec text returned 403 and was not read, so this note makes no claim about its scope or diagram types.
- **ArchiMate 3.2** (The Open Group). The spec at pubs.opengroup.org needs a login and was not read. The Open Group community's introduction says: business layer (organisation, people, services to clients), application layer (applications that support the business; databases and operating systems belong in technology), technology layer (software, hardware, network) (https://archimate-community.pages.opengroup.org/workgroups/archimate-101/).
- In ArchiMate a viewpoint is a set of conventions for a view that answers known stakeholders' concerns; viewpoints should build on one another so the concepts stay connected (same source).
- ArchiMate colour has no formal meaning; the intro advises against the usual yellow/blue/green layer colouring unless layers must be told apart (same source).
- **Value-stream mapping** (Lean Enterprise Institute): a diagram of every step in the material and information flow from order to delivery, drawn as a current-state map and a future-state map (https://www.lean.org/lexicon-terms/value-stream-mapping/).
- Azure lists flowcharts and activity diagrams for business processes as their own diagram type (https://learn.microsoft.com/en-us/azure/well-architected/architect-role/design-diagrams).
- The norm in what was readable is separate views tied by relationships (42010 correspondences, Kruchten's mappings and scenarios, ArchiMate viewpoints). Whether ArchiMate's example "Layered" viewpoint draws all layers on one canvas could not be checked in the spec itself.

## 7. Data-flow diagrams and trust boundaries

- Microsoft's Threat Modeling Tool draws a DFD: external interactor as a square, process as a circle, data store as two parallel lines, data flows between them (https://learn.microsoft.com/en-us/azure/security/develop/threat-modeling-tool-getting-started).
- Trust boundaries are red dotted lines that show where a different party is in control. The tool's example: Active Directory is outside the admins' control (same source).
- Stencils: Process, External interactor (auth providers, browsers, users, web apps), Data store, Data flow (HTTP, HTTPS, RPC …), Trust line/border boundary (internet, machine, sandbox) (https://learn.microsoft.com/en-us/azure/security/develop/threat-modeling-tool-feature-overview).
- Flows are drawn from the sender to the receiver (same source).

## 8. Mobile apps and push providers in the owners' docs

- **Apple:** four parts: your company's provider server, APNs, the user's device, your app. Your server builds a request with the data and the device's identifier and sends it to APNs; APNs delivers it; the OS hands it to the app. You run the provider server and the app; Apple manages everything between (https://developer.apple.com/documentation/usernotifications/setting-up-a-remote-notification-server).
- **Firebase Cloud Messaging:** four layers: message composition (your trusted server or the console), FCM backend (Google), platform transport (Android transport, APNs, web push, outside FCM), and the FCM SDK on the device. The app first registers and gets a token. You run the server and the app (https://firebase.google.com/docs/cloud-messaging/fcm-architecture).
- Both owners split the picture by **who runs each part**, and draw the flow from your server outward to the device.

## 9. Multi-window vs tabs vs linked views (UX evidence)

No primary source found that compares separate windows with tabs or linked views. What tools document:

- Structurizr: many diagrams over one model, moved between by zoom, links, keys and a navigator (https://docs.structurizr.com/server/diagrams/viewer).
- IcePanel: one diagram with overlays (groups, tags, flows) instead of copies (https://docs.icepanel.io/llms-full.txt).
- Microsoft Threat Modeling Tool: diagrams as tabs in one file (https://learn.microsoft.com/en-us/azure/security/develop/threat-modeling-tool-feature-overview).
- Azure: progressive disclosure across diagrams rather than one overloaded diagram (https://learn.microsoft.com/en-us/azure/well-architected/architect-role/design-diagrams).

None of these documents a separate-window design, and none gives user-study evidence for its choice.

## What this means for weave

### Separate tab, separate window, Lens or one canvas

- **Use a separate picture in the same page (option a), one per environment.** C4 (container page), Structurizr (one environment per deployment view), arc42 (copy section 7 per environment), Kruchten (physical view as its own view) and Azure ("layer, don't overload") agree. They all keep where-it-runs apart from what-it-is and give each environment its own picture.
- **Not a separate window (b).** No source recommends one, and no source has evidence for or against it. All the documented tools move between views inside one surface. Silent, not disproven.
- **Not a Lens (c) for the full picture.** A Lens keeps every Component in place. A deployment picture needs nesting boxes (environment, network, host), and the same Component can appear more than once (one instance per node, Structurizr's `instances`). That breaks the Lens rule. A light "Where it runs" Lens that tags each Component with its host, without boxes, would match IcePanel's tag groups; it is a possible extra, not a replacement.
- **Not one mixed canvas (d).** C4 and Azure advise against it. IcePanel disagrees: it puts deployment groups over the logical diagram. That works for small systems with one environment. It does not show several environments, which every other source asks for.
- Kruchten: skip the physical view when everything runs on one machine. weave can hide the tab when a repo shows no deployment evidence.

### Linking deployment nodes to Components

- Follow Structurizr: an instance on a node refers to a Component by its id; it does not become a new Component (https://docs.structurizr.com/dsl/language). Keep the Weave map the one model.
- Copy links between instances from the Component Edges, and let the user limit them with something like deployment groups, so cross-links that can't happen don't appear (https://docs.structurizr.com/dsl/cookbook/deployment-groups/).
- arc42 calls a mapping table the lean option. A "Runs on" table in `weave-map.md` (Component, environment, node path, evidence) fits weave's tables-first rule; loom draws the picture from it.
- Navigation: click an instance to jump to its Component on the Weave map, and a Component's panel lists where it runs (Structurizr's double-click and URL links).
- Evidence: C4 says deployment can be generated from Terraform or CloudFormation. `terraform graph` and Inframap give resource graphs but no link to logical parts; the Component link has to come from weave's own evidence (Dockerfiles, manifests, deploy configs).

### Notation

- **Environments:** one picture each, titled with type and environment (C4 notation).
- **Nesting:** nested boxes from outside in, such as environment, then account or project, region, network, host or cluster, then instances. C4, arc42 and Kruchten all allow nesting. Google's reference text uses region, VPC and subnet, then zone. AWS's group order is in its icon deck, which was not read. No source fixes one order across clouds, so weave can take the order from the provider found.
- **Type shapes:** no source defines shapes for code, infra, data, doc and business. C4 asks only that each element state its type and that a key explain the shapes. The closest fixed vocabularies are the DFD (process circle, interactor square, store as two parallel lines) and ArchiMate's element shapes. Taking a cylinder or two parallel lines for data and a box for code keeps readers' habits. "doc" has no precedent in any source.
- **Colour:** weave's rule (colour is state only) matches C4 (no fixed colours, use them consistently), ArchiMate (no formal colour meaning) and Azure (never colour alone, pair it with pattern).
- **Legend:** always. C4, Azure and AWS's guide all require one, and C4 requires vendor icons to appear in it. If vendor icons are used, keep them unmodified (Azure, AWS).
- **Lines:** C4 lets a line show either dependency or data flow, provided the label matches the arrow. Azure and IcePanel are stricter: arrows go from the caller to the dependency, and responses are shown separately. AWS's networking guide uses solid lines for primary links and dashed for secondary. weave already uses dashed for planned, so the AWS meaning should not be borrowed.

### The phone app with third-party providers

- **Architecture map, "what information flows":** draw each Edge from the side that starts the call (Azure, IcePanel, and the DFD's sender to receiver). Write the information in the label, e.g. "sends event updates to", as C4's FAQ prefers. C4 allows data-flow direction instead, but mixing both on one map breaks C4's own rule that the label match the arrow. For a two-way exchange, Azure wants two arrows, not one double-headed one.
- **Third parties** (calendar service, APNs, FCM, other APIs) are Outside services: drawn outside the repo's boundary, the way C4's context diagram draws external systems. Adding a DFD-style trust boundary (dotted line, Threat Modeling Tool) around what the team runs shows where control changes.
- **Push:** Apple and Google both draw your server sending to the provider, which delivers to the device and app. On the map: App to Backend ("registers device token with"), Backend to APNs/FCM ("sends notification payload to"), APNs/FCM to App ("delivers notification to"). FCM sits in front of APNs for iOS when FCM is used.
- **Infra picture, "where each one runs":** only what the team runs gets nodes (backend hosts, data stores, and the app as a client device node). C4's deployment page is silent on drawing external systems there; Structurizr can place `softwareSystemInstance`s but does not say to. A safe reading: show Outside services as plain boxes at the edge, outside every environment box, with the network path to them, and no nesting inside.
- **Sequences:** one specific journey (a calendar change reaching a push) is a C4 dynamic diagram or an IcePanel Flow, which weave already has as a Flow. C4 advises using these sparingly.

### Where business work goes

- The sources that could be read keep business process in its own view, tied to systems by relationships: ArchiMate's layers and viewpoints, value-stream maps as their own diagram, Azure's flowcharts as a separate type, 42010's correspondences. Kruchten's scenarios are the "+1" that ties the views together.
- For weave: business work fits best as Flows and Journeys (scenario-shaped, citing the Components they cross), or as its own picture. It fits worst as boxes among the code Components on the Weave map. If a "business" Type stays, draw it outside the code boundary like an Outside service and link it with a "serves" Edge (ArchiMate's serving idea).
- Unchecked: BPMN's scope and ArchiMate's Layered viewpoint (both spec texts were blocked). Read them before writing an ADR that cites them.

## Sources not readable on 2026-12-15

- BPMN 2.0.2 at omg.org: 403.
- ArchiMate 3.2 at pubs.opengroup.org: login required.
- AWS icon deck (inside the icon package download): not downloaded.
- Google Cloud icons page: did not render as text.
- ISO/IEC/IEEE 42010 standard text: paywalled; the conceptual-model page on iso-architecture.org was read instead.
