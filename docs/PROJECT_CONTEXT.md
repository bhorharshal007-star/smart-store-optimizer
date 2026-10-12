# Smart Store Optimizer — source and scope

Academic source: **IdeaSpark Poster 1905 (1).pdf**, attached to the user's ChatGPT conversation **Innovative Project Ideas**, retrieved 11 October 2026. The poster and requirement screenshot were inspected. The conversation tool exposed the user messages and attachments, but its older assistant answers were content references rather than full text. Additional long-term concepts below therefore follow the current user brief.

- MIT ADT University, School of Computing; Department of Computer Science & Engineering
- Class: SY; Group ID: 1905
- Team: Harshal Bhor, Shrushti Zurunge, Pranjali Priya, Tushar Darade
- Faculty guide: Dr. Abhishek Dhore

## Original proposal

The poster describes e-commerce problems with traditional single-threaded traffic management, static pricing, and unoptimized delivery logistics. Its proposed distributed platform would combine concurrent Java transaction processing with Python pricing and truck-packing optimization. These are proposal objectives, not verified MVP capabilities.

The poster's four planned modules are:

1. Java Concurrent Transaction Management
2. Python Dynamic Pricing Engine
3. Logistical Packing Optimizer (Dynamic Programming)
4. Distributed Architecture and Database Integration

## This demonstration

The current user brief narrows the implementation to a responsive inventory dashboard with a real FastAPI backend, SQLite persistence, deterministic low-stock detection, editable products, data-driven metrics, activity history, and a read-only sales simulation. The rule is strictly **quantity < minimum threshold**. Equality is sufficient stock. Restocking suggestions cover only the shortfall to the threshold; they are not a demand forecast or purchasing optimization.

The supplied screenshot lists five immediate requirements: simple dashboard, five sample products, working Python low-stock code, architecture diagram, and progress/future-plan slide. The deck uses the exact Hindi titles supplied in the current brief.

Digital Twin, Java concurrency, AI dynamic pricing, packing, multi-warehouse intelligence, and chaos/recovery simulation remain future concepts. The current algorithm and what-if simulator are rule-based, not trained AI.
