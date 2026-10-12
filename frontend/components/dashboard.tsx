"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  Activity as ActivityIcon,
  ArrowDownToLine,
  ArrowRight,
  ArrowUpRight,
  BarChart3,
  Bell,
  Box,
  Boxes,
  Check,
  CheckCircle2,
  ChevronRight,
  CircleHelp,
  Database,
  FlaskConical,
  GitBranch,
  Headphones,
  IndianRupee,
  Keyboard,
  Layers3,
  LayoutDashboard,
  LoaderCircle,
  Menu,
  Monitor,
  Mouse,
  Package,
  Plus,
  RefreshCw,
  Search,
  Server,
  Settings2,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  Trash2,
  TriangleAlert,
  Users,
  Warehouse,
  X,
  Pencil,
  Cable,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  api,
  currency,
  filterProducts,
  sortProducts,
  validateProduct,
  csvCell,
  type Product,
  type ProductInput,
  type Summary,
  type Activity,
  type Simulation,
} from "@/lib/inventory";

type View =
  | "Dashboard"
  | "Inventory"
  | "Stock Alerts"
  | "Analytics"
  | "Activity"
  | "System Architecture"
  | "Future Innovations";
const navigation = [
  { name: "Dashboard", icon: LayoutDashboard },
  { name: "Inventory", icon: Boxes },
  { name: "Stock Alerts", icon: Bell },
  { name: "Analytics", icon: BarChart3 },
  { name: "Activity", icon: ActivityIcon },
  { name: "System Architecture", icon: GitBranch },
] as const;
const pageCopy: Record<View, { title: string; description: string }> = {
  Dashboard: {
    title: "Inventory overview",
    description:
      "A clear view of your store. Every product, every unit, in sync.",
  },
  Inventory: {
    title: "Your inventory",
    description: "Keep your catalog accurate and your shelves ready.",
  },
  "Stock Alerts": {
    title: "Stock alerts",
    description: "See what needs attention and plan your next restock.",
  },
  Analytics: {
    title: "Inventory insights",
    description: "Understand today’s stock and explore tomorrow’s scenarios.",
  },
  Activity: {
    title: "Every change, in view",
    description: "A saved history of products added, edited, restocked, and removed.",
  },
  "System Architecture": {
    title: "Built for clarity",
    description:
      "Explore the working MVP and the architecture we’re planning next.",
  },
  "Future Innovations": {
    title: "What comes next",
    description: "The long-term vision for smarter retail operations.",
  },
};
function ProductIcon({ name }: { name: string }) {
  const lower = name.toLowerCase();
  const Icon = lower.includes("mouse")
    ? Mouse
    : lower.includes("keyboard")
      ? Keyboard
      : lower.includes("headphone")
        ? Headphones
        : lower.includes("cable")
          ? Cable
          : lower.includes("stand")
            ? Monitor
            : Package;
  return (
    <div
      className={`product-icon ${lower.includes("keyboard") ? "violet" : lower.includes("headphone") ? "peach" : lower.includes("cable") ? "mint" : "blue"}`}
    >
      <Icon size={20} />
    </div>
  );
}
function Badge({ product }: { product: Pick<Product, "status" | "severity"> }) {
  return (
    <span
      className={`badge ${product.severity === "critical" || product.status === "LOW STOCK" ? "low" : "healthy"}`}
    >
      <span className="status-dot" />
      {product.severity === "critical"
        ? "Out of stock"
        : product.status === "LOW STOCK"
          ? "Low stock"
          : "In stock"}
    </span>
  );
}
function Modal({
  title,
  description,
  children,
  onClose,
}: {
  title: string;
  description?: string;
  children: ReactNode;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const elements = () =>
      Array.from(
        ref.current?.querySelectorAll<HTMLElement>(
          'button:not([disabled]),input:not([disabled]),select:not([disabled]),[tabindex="0"]',
        ) || [],
      );
    (ref.current?.querySelector<HTMLElement>("input") || elements()[0])?.focus();
    const shell = document.querySelector<HTMLElement>(".workspace-content");
    if (shell) shell.inert = true;
    const listener = (event: KeyboardEvent) => {
      if (event.key === "Escape") closeRef.current();
      if (event.key === "Tab") {
        const targets = elements();
        const first = targets[0];
        const last = targets[targets.length - 1];
        if (!ref.current?.contains(document.activeElement)) {
          event.preventDefault();
          first?.focus();
        } else if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last?.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first?.focus();
        }
      }
    };
    document.addEventListener("keydown", listener);
    return () => {
      document.body.style.overflow = overflow;
      if (shell) shell.inert = false;
      document.removeEventListener("keydown", listener);
      previous?.focus();
    };
  }, []);
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby="modal-title"
        aria-describedby={description ? "modal-description" : undefined}
        className="modal"
      >
        <div className="modal-heading">
          <div>
            <h2 id="modal-title">{title}</h2>
            {description ? <p id="modal-description">{description}</p> : null}
          </div>
          <button
            type="button"
            className="icon-button"
            aria-label="Close dialog"
            onClick={onClose}
          >
            <X size={20} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
function ProductForm({
  product,
  onClose,
  onSave,
}: {
  product: Product | null;
  onClose: () => void;
  onSave: (value: ProductInput, id?: number) => Promise<void>;
}) {
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const value = {
      name: String(data.get("name") || "").trim(),
      price: Number(data.get("price")),
      quantity: Number(data.get("quantity")),
      min_threshold: Number(data.get("threshold")),
    };
    const validation = validateProduct(value);
    if (validation) {
      setError(validation);
      return;
    }
    setPending(true);
    setError("");
    try {
      await onSave(value, product?.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save product.");
    } finally {
      setPending(false);
    }
  }
  return (
    <Modal
      title={product ? "Edit product" : "Add a product"}
      description="Changes are saved to your store’s inventory."
      onClose={() => {
        if (!pending) onClose();
      }}
    >
      <form onSubmit={submit} className="product-form">
        <label>
          Product name
          <input
            name="name"
            defaultValue={product?.name || ""}
            placeholder="e.g. Wireless Mouse"
            required
            maxLength={120}
            autoComplete="off"
          />
        </label>
        <label>
          Price (₹)
          <input
            name="price"
            type="number"
            step="0.01"
            min="0"
            max="10000000"
            defaultValue={product?.price ?? ""}
            placeholder="0.00"
            required
          />
        </label>
        <div className="form-grid">
          <label>
            Stock quantity
            <input
              name="quantity"
              type="number"
              step="1"
              min="0"
              max="1000000"
              defaultValue={product?.quantity ?? 0}
              required
            />
          </label>
          <label>
            Minimum threshold
            <input
              name="threshold"
              type="number"
              step="1"
              min="0"
              max="1000000"
              defaultValue={product?.min_threshold ?? 10}
              required
            />
          </label>
        </div>
        <div className="info-note">
          <ShieldCheck size={17} />
          <span>
            Low stock is flagged when quantity falls below the minimum
            threshold.
          </span>
        </div>
        {error ? (
          <div role="alert" className="form-error">
            {error}
          </div>
        ) : null}
        <div className="modal-actions">
          <button
            className="button secondary"
            type="button"
            disabled={pending}
            onClick={onClose}
          >
            Cancel
          </button>
          <button className="button primary" disabled={pending}>
            {pending ? (
              <LoaderCircle size={17} className="spin" />
            ) : (
              <Check size={17} />
            )}{" "}
            {pending ? "Saving…" : product ? "Save changes" : "Add product"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
function EmptyInventory({ onAdd }: { onAdd: () => void }) {
  return (
    <div className="empty-inventory">
      <div className="empty-illustration" aria-hidden="true">
        <Package size={60} strokeWidth={1.4} />
        <span className="empty-orbit"><Sparkles size={22} /></span>
      </div>
      <div className="eyebrow">A FRESH START FOR YOUR STORE</div>
      <h3>Great stores start with one product.</h3>
      <p>Your shelves are a blank canvas. Add your first product and we’ll help you track stock, catch shortages, and keep everything in sync.</p>
      <button className="button primary" onClick={onAdd}><Plus size={18} />Add your first product</button>
      <div className="empty-steps">
        <div><span>01</span><strong>Build your catalog</strong><small>Add a name and a price.</small></div>
        <div><span>02</span><strong>Set your stock</strong><small>Enter units and a minimum.</small></div>
        <div><span>03</span><strong>Stay one step ahead</strong><small>Get alerts when stock runs low.</small></div>
      </div>
    </div>
  );
}

function RestockForm({ product, onClose, onSave }: {
  product: Product;
  onClose: () => void;
  onSave: (product: Product, quantity: number) => Promise<void>;
}) {
  const [quantity, setQuantity] = useState(String(Math.max(1, product.restock_quantity)));
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const amount = Number(quantity);
  const valid = quantity !== "" && Number.isInteger(amount) && amount > 0 && amount + product.quantity <= 1_000_000;
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!valid) { setError("Enter a positive whole number. Total stock cannot exceed 10,00,000 units."); return; }
    setPending(true);
    setError("");
    try { await onSave(product, amount); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not restock this product."); }
    finally { setPending(false); }
  }
  return (
    <Modal title="Receive stock" description={`Add newly received units to ${product.name}.`} onClose={() => { if (!pending) onClose(); }}>
      <form className="product-form" onSubmit={submit}>
        <div className="delete-product"><ProductIcon name={product.name} /><div><strong>{product.name}</strong><p>SKU-{String(product.id).padStart(3, "0")} · Minimum {product.min_threshold} units</p></div></div>
        <label>Units received<input type="number" min="1" max={1_000_000 - product.quantity} step="1" required value={quantity} onChange={(event) => setQuantity(event.target.value)} disabled={pending} /></label>
        <div className="quick-filters" aria-label="Suggested delivery quantities">
          {[...new Set([...(product.restock_quantity ? [product.restock_quantity] : []), 10, 25, 50])].map((value) => <button type="button" className={`filter-chip ${amount === value ? "active" : ""}`} key={value} onClick={() => setQuantity(String(value))} disabled={pending || product.quantity + value > 1_000_000}>+{value} units</button>)}
        </div>
        <div className="restock-preview" aria-live="polite"><div><span>Available now</span><strong>{product.quantity}</strong></div><ArrowRight size={20} /><div><span>After delivery</span><strong>{valid ? product.quantity + amount : "—"}</strong></div></div>
        <div className="info-note"><ShieldCheck size={18} /><span>New units are added to the latest saved stock. This delivery is recorded in your activity history.</span></div>
        {error ? <div className="form-error" role="alert">{error}</div> : null}
        <div className="modal-actions"><button type="button" className="button secondary" onClick={onClose} disabled={pending}>Cancel</button><button className="button primary" disabled={pending || !valid}>{pending ? <LoaderCircle size={17} className="spin" /> : <Package size={17} />}{pending ? "Receiving…" : "Confirm restock"}</button></div>
      </form>
    </Modal>
  );
}

function ActivityList({ activities, filtered = false }: { activities: Activity[]; filtered?: boolean }) {
  return <div className="activity-list">{activities.map((activity) => (
    <div className="activity-item" key={activity.id}>
      <div className={`activity-icon ${activity.action === "deleted" ? "peach" : activity.action === "restocked" ? "mint" : "blue"}`}>
        {activity.action === "deleted" ? <Trash2 size={16} /> : activity.action === "updated" ? <Pencil size={16} /> : activity.action === "restocked" ? <Package size={16} /> : <Plus size={16} />}
      </div>
      <div><strong>{activity.product_name}</strong><p>{activity.details}</p><span>{new Date(activity.created_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</span></div>
    </div>
  ))}{!activities.length ? <div className="empty-state compact"><ActivityIcon size={32} /><h3>{filtered ? "No matching activity yet" : "Your story starts here"}</h3><p>{filtered ? "Choose All activity to see your latest inventory changes." : "Product changes and deliveries will appear here as you work."}</p></div> : null}</div>;
}

function StockChart({ products }: { products: Product[] }) {
  if (!products.length) return <div className="empty-state compact"><BarChart3 size={36} /><h3>A clearer picture is on its way</h3><p>Add products to see your stock levels and minimums here.</p></div>;
  const data = products.map((product) => ({
    id: product.id,
    name: product.name,
    quantity: product.quantity,
    threshold: product.min_threshold,
    low: product.status === "LOW STOCK",
  }));
  return (
    <div className="chart-scroll" tabIndex={0} aria-label="Scrollable stock chart">
    <div
      className="chart-wrap"
      style={{ height: Math.max(230, products.length * 54) }}
      role="img"
      aria-label={products.map((product) => `${product.name}: ${product.quantity} available, minimum ${product.min_threshold}`).join(". ")}
    >
      <ResponsiveContainer width="100%" height="100%">
        <BarChart
          layout="vertical"
          data={data}
          margin={{ top: 12, right: 28, left: 0, bottom: 8 }}
          barGap={3}
        >
          <CartesianGrid
            strokeDasharray="3 5"
            horizontal={false}
            stroke="#e8edf5"
          />
          <XAxis
            type="number"
            allowDecimals={false}
            tick={{ fill: "#52627a", fontSize: 12 }}
            tickLine={false}
            axisLine={false}
          />
          <YAxis
            type="category"
            dataKey="name"
            width={110}
            interval={0}
            tickFormatter={(value) => String(value).length > 15 ? `${String(value).slice(0, 14)}…` : String(value)}
            tick={{ fill: "#52627a", fontSize: 12 }}
            tickLine={false}
            axisLine={false}
            allowDecimals={false}
          />
          <Tooltip
            cursor={{ fill: "#f4f7fc" }}
            contentStyle={{
              borderRadius: 12,
              border: "1px solid #e8edf5",
              fontSize: 12,
            }}
          />
          <Bar
            dataKey="quantity"
            isAnimationActive={false}
            name="Available units"
            radius={[0, 5, 5, 0]}
            maxBarSize={14}
          >
            {data.map((item) => (
              <Cell key={item.id} fill={item.low ? "#eb806a" : "#3d73f3"} />
            ))}
          </Bar>
          <Bar
            dataKey="threshold"
            isAnimationActive={false}
            name="Minimum threshold"
            fill="#a9dcd6"
            radius={[0, 4, 4, 0]}
            maxBarSize={7}
          />
        </BarChart>
      </ResponsiveContainer>
    </div>
    </div>
  );
}
function Architecture() {
  return (
    <div className="architecture-content">
      <section className="card architecture-card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">CURRENT IMPLEMENTATION</div>
            <h2>A small, connected system</h2>
            <p>Every inventory change flows through the real Python API.</p>
          </div>
          <span className="badge healthy">
            <span className="status-dot" />
            Working MVP
          </span>
        </div>
        <div className="architecture-flow">
          <div className="architecture-node">
            <Users />
            <h3>Store admin</h3>
            <p>View, manage & simulate</p>
          </div>
          <ArrowRight className="flow-arrow" />
          <div className="architecture-node">
            <Monitor />
            <h3>Next.js dashboard</h3>
            <p>React · TypeScript</p>
          </div>
          <ArrowRight className="flow-arrow" />
          <div className="architecture-node">
            <Server />
            <h3>FastAPI backend</h3>
            <p>Validated REST endpoints</p>
          </div>
          <ArrowRight className="flow-arrow" />
          <div className="architecture-node">
            <Layers3 />
            <h3>Inventory services</h3>
            <p>Python stock detection</p>
          </div>
        </div>
        <div className="architecture-detail">
          <div className="logic-box">
            <div className="mini-icon blue">
              <Settings2 size={20} />
            </div>
            <div>
              <strong>One clear rule</strong>
              <code>quantity &lt; min_threshold → LOW STOCK</code>
              <p>
                Services calculate status, value and recommended restocking.
                Responses update the dashboard and alerts.
              </p>
            </div>
          </div>
          <div className="database-box">
            <Database size={29} />
            <div>
              <h3>SQLite database</h3>
              <p>Inventory services ↔ persistent storage</p>
              <span>Products + activity history</span>
            </div>
          </div>
        </div>
        <div className="info-note">
          <FlaskConical size={17} />
          <span>
            The what-if simulator reads inventory and returns a hypothetical
            result. It never writes changes to the database.
          </span>
        </div>
      </section>
      <section className="card architecture-card future-architecture">
        <div className="card-heading">
          <div>
            <div className="eyebrow">PLANNED EXTENSION</div>
            <h2>Room to grow</h2>
            <p>Proposed architecture. These modules are not implemented.</p>
          </div>
          <span className="future-label">Future scope</span>
        </div>
        <div className="future-flow">
          <span>Frontend</span>
          <ArrowRight />
          <span>
            Java Spring Boot
            <br />
            <small>Concurrent transactions</small>
          </span>
          <ArrowRight />
          <span>PostgreSQL</span>
          <span className="bidirectional">↔</span>
          <span>
            Python intelligence
            <br />
            <small>Pricing · packing · warehouse</small>
          </span>
        </div>
      </section>
    </div>
  );
}
function Innovations() {
  const concepts = [
    {
      icon: Layers3,
      title: "Digital Twin of the Store",
      text: "Model a virtual store to explore operational decisions before applying them.",
    },
    {
      icon: GitBranch,
      title: "Concurrent Transaction Engine",
      text: "Manage concurrent checkout traffic with a planned Java Spring Boot service.",
    },
    {
      icon: Sparkles,
      title: "AI Dynamic Pricing Engine",
      text: "Explore demand-aware pricing with Python intelligence services.",
    },
    {
      icon: Box,
      title: "3D Packing Optimization",
      text: "Plan efficient package arrangements and reduce unused shipping space.",
    },
    {
      icon: Warehouse,
      title: "Multi-Warehouse Intelligence",
      text: "Coordinate stock visibility and replenishment across locations.",
    },
    {
      icon: ShieldCheck,
      title: "Chaos & Recovery Simulator",
      text: "Explore service disruptions and test planned recovery strategies.",
    },
  ];
  return (
    <>
      <div className="vision-banner">
        <Sparkles size={30} />
        <div>
          <div className="eyebrow">THE LONG-TERM VISION</div>
          <h2>Predict. Optimize. Simulate.</h2>
          <p>
            An intelligent platform for better retail decisions, built on a
            reliable inventory foundation.
          </p>
        </div>
        <span className="future-label">Concepts · not implemented</span>
      </div>
      <div className="innovation-grid">
        {concepts.map(({ icon: Icon, title, text }, index) => (
          <article className="card innovation-card" key={title}>
            <div className="innovation-top">
              <div className="mini-icon blue">
                <Icon size={22} />
              </div>
              <span>0{index + 1}</span>
            </div>
            <h2>{title}</h2>
            <p>{text}</p>
            <span className="future-label">Planned</span>
          </article>
        ))}
      </div>
    </>
  );
}
function Simulator({ products }: { products: Product[] }) {
  const [selected, setSelected] = useState("");
  const [quantity, setQuantity] = useState("1");
  const [result, setResult] = useState<Simulation | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const simulationGeneration = useRef(0);
  const productId = products.some((product) => String(product.id) === selected)
    ? selected
    : String(products[0]?.id || "");
  useEffect(() => {
    simulationGeneration.current += 1;
    setResult(null);
  }, [products]);
  async function simulate(event: FormEvent) {
    event.preventDefault();
    const generation = ++simulationGeneration.current;
    const sale = Number(quantity);
    if (!Number.isInteger(sale) || sale < 0) {
      setError("Enter a whole sales quantity of zero or more.");
      return;
    }
    setPending(true);
    setError("");
    try {
      const response = await api<Simulation>("/simulate", {
        method: "POST",
        body: JSON.stringify({
          sales: [{ product_id: Number(productId), quantity: sale }],
        }),
      });
      if (generation === simulationGeneration.current) setResult(response);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Simulation failed.");
    } finally {
      setPending(false);
    }
  }
  const changed = result?.products.find(
    (product) => String(product.id) === productId,
  );
  return (
    <section className="card simulator-card">
      <div className="card-heading">
        <div>
          <div className="eyebrow">EXPLORE A SCENARIO</div>
          <h2>What-if inventory simulator</h2>
          <p>Preview a hypothetical sale before making a decision.</p>
        </div>
        <div className="mini-icon violet">
          <FlaskConical size={22} />
        </div>
      </div>
      <form onSubmit={simulate} className="simulation-form">
        <label>
          Product
          <select
            value={productId}
            onChange={(event) => {
              setSelected(event.target.value);
              setResult(null);
            }}
            disabled={pending || !products.length}
          >
            {products.map((product) => (
              <option key={product.id} value={product.id}>
                {product.name} ({product.quantity} available)
              </option>
            ))}
          </select>
        </label>
        <label>
          Hypothetical units sold
          <input
            value={quantity}
            disabled={pending}
            onChange={(event) => {
              setQuantity(event.target.value);
              setResult(null);
            }}
            type="number"
            min="0"
            step="1"
            required
          />
        </label>
        <button
          className="button primary"
          disabled={pending || !products.length}
        >
          {pending ? (
            <LoaderCircle size={17} className="spin" />
          ) : (
            <FlaskConical size={17} />
          )}
          Run simulation
        </button>
      </form>
      {error ? (
        <div role="alert" className="form-error">
          {error}
        </div>
      ) : null}
      {result && changed ? (
        <div className="simulation-results" role="status">
          <div>
            <span>Current quantity</span>
            <strong>{changed.quantity}</strong>
          </div>
          <ArrowRight size={21} />
          <div>
            <span>Projected quantity</span>
            <strong>{changed.projected_quantity}</strong>
          </div>
          <div>
            <span>Projected status</span>
            <Badge
              product={{
                status: changed.projected_status,
                severity: changed.projected_severity,
              }}
            />
          </div>
          <div>
            <span>Restock to threshold</span>
            <strong>
              {changed.projected_restock_quantity}
              <small> units</small>
            </strong>
          </div>
          {changed.unmet_demand > 0 ? (
            <p className="unmet">
              {changed.unmet_demand} units of demand exceed available stock.
              Projected stock is capped at zero.
            </p>
          ) : null}
        </div>
      ) : null}
      <div className="info-note">
        <ShieldCheck size={17} />
        <span>
          Simulation only · no inventory is changed. This is a rule-based
          scenario, not an AI prediction.
        </span>
      </div>
    </section>
  );
}

export default function Dashboard() {
  const [view, setView] = useState<View>("Dashboard");
  const [products, setProducts] = useState<Product[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [activities, setActivities] = useState<Activity[]>([]);
  const [alerts, setAlerts] = useState<Product[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [lastSync, setLastSync] = useState<Date | null>(null);
  const [toast, setToast] = useState("");
  const [editor, setEditor] = useState<Product | null | undefined>(undefined);
  const [restocking, setRestocking] = useState<Product | null>(null);
  const [deleting, setDeleting] = useState<Product | null>(null);
  const [deletePending, setDeletePending] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [sort, setSort] = useState("name");
  const [activityFilter, setActivityFilter] = useState("all");
  const [mobileOpen, setMobileOpen] = useState(false);
  const sidebarRef = useRef<HTMLElement>(null);
  const refreshGeneration = useRef(0);
  const refresh = useCallback(async () => {
    const generation = ++refreshGeneration.current;
    try {
      const [nextProducts, nextSummary, nextActivities, nextAlerts] =
        await Promise.all([
          api<Product[]>("/products"),
          api<Summary>("/summary"),
          api<Activity[]>("/activity?limit=100"),
          api<Product[]>("/low-stock"),
        ]);
      // A response started before a later save/refresh must never restore stale data.
      if (generation !== refreshGeneration.current) return;
      setProducts(nextProducts);
      setSummary(nextSummary);
      setActivities(nextActivities);
      setAlerts(nextAlerts);
      setLastSync(new Date());
      setError("");
    } catch (error) {
      if (generation === refreshGeneration.current) throw error;
    }
  }, []);
  useEffect(() => {
    refresh()
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [refresh]);
  useEffect(() => {
    if (!toast) return;
    const timeout = setTimeout(() => setToast(""), 5000);
    return () => clearTimeout(timeout);
  }, [toast]);
  useEffect(() => {
    if (!mobileOpen) return;
    const desktop = window.matchMedia("(min-width: 801px)");
    const onResize = () => { if (desktop.matches) setMobileOpen(false); };
    desktop.addEventListener("change", onResize);
    const previous = document.activeElement as HTMLElement | null;
    const shell = document.querySelector<HTMLElement>(".main-shell");
    if (shell) shell.inert = true;
    const priorOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const focusable = () => Array.from(sidebarRef.current?.querySelectorAll<HTMLElement>("a, button") || []).filter((el) => el.getClientRects().length);
    focusable()[0]?.focus();
    const keydown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMobileOpen(false);
      if (event.key === "Tab") {
        const items = focusable();
        const first = items[0]; const last = items[items.length - 1];
        if (!sidebarRef.current?.contains(document.activeElement)) { event.preventDefault(); first?.focus(); }
        else if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
      }
    };
    document.addEventListener("keydown", keydown);
    return () => { desktop.removeEventListener("change", onResize); document.removeEventListener("keydown", keydown); document.body.style.overflow = priorOverflow; if (shell) shell.inert = false; previous?.focus(); };
  }, [mobileOpen]);
  async function reload() {
    setRefreshing(true);
    try {
      await refresh();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not refresh inventory.",
      );
    } finally {
      setRefreshing(false);
    }
  }
  function navigate(next: View) {
    setView(next);
    setMobileOpen(false);
  }
  async function saveProduct(value: ProductInput, id?: number) {
    await api(id ? `/products/${id}` : "/products", {
      method: id ? "PATCH" : "POST",
      body: JSON.stringify(value),
    });
    setEditor(undefined);
    if (!id) { setQuery(""); setFilter("all"); }
    setToast(
      id ? "Product updated successfully." : "Product added to your inventory.",
    );
    try {
      await refresh();
    } catch (err) {
      setError(
        "Your product was saved, but the dashboard could not refresh. Use Retry to load the latest inventory.",
      );
    }
  }
  async function restockProduct(product: Product, quantity: number) {
    await api<Product>(`/products/${product.id}/restock`, { method: "POST", body: JSON.stringify({ quantity }) });
    setRestocking(null);
    setToast(`${quantity} units received for ${product.name}.`);
    try { await refresh(); }
    catch { setError("Stock was received, but the dashboard could not refresh. Use Retry to load the latest inventory."); }
    document.getElementById("page-title")?.focus();
  }
  async function deleteProduct() {
    if (!deleting) return;
    setDeletePending(true);
    setDeleteError("");
    try {
      await api(`/products/${deleting.id}`, { method: "DELETE" });
      setToast(`${deleting.name} removed from inventory.`);
      setDeleting(null);
      try {
        await refresh();
      } catch (err) {
        setError(
          "Your product was deleted, but the dashboard could not refresh. Use Retry to load the latest inventory.",
        );
      }
    } catch (err) {
      setDeleteError(
        err instanceof Error ? err.message : "Could not delete product.",
      );
    } finally {
      setDeletePending(false);
      document.getElementById("page-title")?.focus();
    }
  }
  function exportInventory() {
    const rows = [
      [
        "Product",
        "Price INR",
        "Quantity",
        "Minimum threshold",
        "Status",
        "Inventory value INR",
      ],
      ...filtered.map((product) => [
        product.name,
        product.price,
        product.quantity,
        product.min_threshold,
        product.status,
        product.inventory_value,
      ]),
    ];
    const csv = rows.map((row) => row.map(csvCell).join(",")).join("\r\n");
    const url = URL.createObjectURL(
      new Blob(["\uFEFF" + csv], { type: "text/csv;charset=utf-8;" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = "smart-store-inventory.csv";
    a.click();
    URL.revokeObjectURL(url);
    setToast("Inventory exported as a CSV file.");
  }
  const filtered = sortProducts(filterProducts(products, query, filter), sort);
  const health =
    summary && summary.total_products
      ? Math.round(
          ((summary.total_products - summary.low_stock_count) /
            summary.total_products) *
            100,
        )
      : 0;
  const copy = pageCopy[view];
  const inventoryTable = (
    <section className="card inventory-card">
      <div className="card-heading inventory-heading">
        <div>
          <h2>
            Product inventory{" "}
            <span className="count-tag">{products.length}</span>
          </h2>
          <p>Your catalog, connected to live stock levels.</p>
        </div>
        <button
          className="text-button"
          onClick={exportInventory}
          disabled={!filtered.length || !lastSync}
        >
          <ArrowDownToLine size={15} />
          Export CSV
        </button>
      </div>
      {products.length > 0 ? <><div className="quick-filters inventory-tabs" aria-label="Quick stock filters">
        {[["all", "All products", products.length], ["low", "Low stock", alerts.length], ["out", "Out of stock", products.filter((p) => p.quantity === 0).length]].map(([value, label, count]) => <button className={`filter-chip ${filter === value ? "active" : ""}`} aria-pressed={filter === value} key={value} onClick={() => setFilter(String(value))}>{label}<span>{count}</span></button>)}
      </div><div className="table-tools">
        <div className="search-field">
          <Search size={17} />
          <input
            aria-label="Search products"
            placeholder="Search by product or SKU…"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          {query ? (
            <button
              className="icon-button"
              aria-label="Clear search"
              onClick={() => setQuery("")}
            >
              <X size={14} />
            </button>
          ) : null}
        </div>
        <select
          aria-label="Filter products by stock status"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
        >
          <option value="all">All stock statuses</option>
          <option value="low">Low stock</option>
          <option value="healthy">In stock</option>
          <option value="out">Out of stock</option>
        </select>
        <select aria-label="Sort products" value={sort} onChange={(event) => setSort(event.target.value)}><option value="name">Name A–Z</option><option value="stock">Lowest stock</option><option value="value">Highest value</option><option value="newest">Newest first</option></select>
      </div></> : null}
      {filtered.length ? <div className="table-scroll" role="region" aria-label="Product inventory table" tabIndex={0}>
        <table>
          <caption className="sr-only">Product catalog with current prices, quantities, thresholds and actions</caption>
          <thead>
            <tr>
              <th>PRODUCT</th>
              <th>PRICE</th>
              <th>STOCK</th>
              <th>STATUS</th>
              <th className="actions-head">ACTIONS</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((product) => (
              <tr key={product.id}>
                <td>
                  <div className="product-cell">
                    <ProductIcon name={product.name} />
                    <div>
                      <strong>{product.name}</strong>
                      <span>SKU-{String(product.id).padStart(3, "0")}</span>
                    </div>
                  </div>
                </td>
                <td className="price-cell">{currency(product.price)}</td>
                <td>
                  <div className="stock-cell">
                    <strong
                      className={
                        product.status === "LOW STOCK" ? "text-red" : ""
                      }
                    >
                      {product.quantity}
                      <span> units</span>
                    </strong>
                    <span>Min. {product.min_threshold}</span>
                  </div>
                </td>
                <td>
                  <Badge product={product} />
                </td>
                <td>
                  <div className="row-actions">
                    <button className="icon-button restock-button" aria-label={`Restock ${product.name}`} title="Receive stock" onClick={() => setRestocking(product)} disabled={product.quantity >= 1_000_000}><Plus size={17} /></button>
                    <button
                      className="icon-button"
                      aria-label={`Edit ${product.name}`}
                      onClick={() => setEditor(product)}
                    >
                      <Pencil size={15} />
                    </button>
                    <button
                      className="icon-button danger-hover"
                      aria-label={`Delete ${product.name}`}
                      onClick={() => {
                        setDeleting(product);
                        setDeleteError("");
                      }}
                    >
                      <Trash2 size={15} />
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div> : loading ? <div className="empty-state" role="status"><LoaderCircle className="spin" size={32} /><h3>Getting your shelves ready…</h3><p>Loading your saved inventory.</p></div> : !lastSync ? <div className="empty-state"><TriangleAlert size={32} /><h3>Let’s reconnect your store</h3><p>Your inventory is unavailable right now. Retry when the inventory service is ready.</p><button className="button secondary" onClick={reload} disabled={refreshing}>Retry connection</button></div> : !products.length ? <EmptyInventory onAdd={() => setEditor(null)} /> : <div className="empty-state"><Search size={34} /><h3>No products found</h3><p>Try a different name, SKU, or stock filter.</p><button className="button secondary" onClick={() => { setQuery(""); setFilter("all"); }}>Clear search & filters</button></div>}
      {products.length ? <div className="table-footer">
        <span role="status" aria-live="polite">
          Showing {filtered.length} of {products.length} products
        </span>
        <span>
          <span className="tiny-dot" />
          Persistent inventory
        </span>
      </div> : null}
    </section>
  );
  return (
    <div className="app-shell">
      <div className="workspace-content">
      <a className="skip-link" href="#main-content">Skip to content</a>
      <aside ref={sidebarRef} id="workspace-navigation" className={`sidebar ${mobileOpen ? "mobile-open" : ""}`}>
        <button className="icon-button mobile-close" aria-label="Close navigation" onClick={() => setMobileOpen(false)}><X size={20} /></button>
        <a
          className="brand"
          href="#"
          onClick={(event) => {
            event.preventDefault();
            navigate("Dashboard");
          }}
          aria-label="Smart Store Optimizer dashboard"
        >
          <div className="brand-mark">
            <Layers3 size={27} strokeWidth={1.8} />
          </div>
          <div>
            smartstore<span>OPTIMIZER</span>
          </div>
        </a>
        <div className="workspace-switch">
          <div className="workspace-icon">
            <ShoppingBag size={18} />
          </div>
          <div>
            <strong>My retail workspace</strong>
            <span>Admin dashboard</span>
          </div>
          <span className="workspace-dot" />
        </div>
        <div className="nav-label">WORKSPACE</div>
        <nav aria-label="Main navigation">
          {navigation.map(({ name, icon: Icon }) => (
            <button
              key={name}
              aria-current={view === name ? "page" : undefined}
              className={`nav-item ${view === name ? "active" : ""}`}
              onClick={() => navigate(name)}
            >
              <Icon size={19} />
              <span>{name}</span>
              {name === "Stock Alerts" && alerts.length ? (
                <span className="nav-count">{alerts.length}</span>
              ) : null}
            </button>
          ))}
        </nav>
        <div className="nav-label explore-label">EXPLORE</div>
        <button
          className={`nav-item ${view === "Future Innovations" ? "active" : ""}`}
          onClick={() => navigate("Future Innovations")}
        >
          <Sparkles size={19} />
          <span>Future Innovations</span>
          <span className="new-tag">SOON</span>
        </button>
        <div className="sidebar-bottom">
          <div className="project-card">
            <div className="project-icon">
              <Layers3 size={21} />
              <span>MVP</span>
            </div>
            <strong>Built for smarter retail.</strong>
            <p>
              A reliable foundation.
              <br />
              An intelligent future.
            </p>
            <button onClick={() => navigate("System Architecture")}>
              Explore the architecture <ArrowUpRight size={14} />
            </button>
          </div>
          <div className="admin-profile">
            <span className="avatar">SA</span>
            <div>
              <strong>Store admin</strong>
              <span>Local demo workspace</span>
            </div>
            <ShieldCheck size={16} />
          </div>
        </div>
      </aside>
      {mobileOpen ? (
        <button
          className="sidebar-overlay"
          aria-label="Close navigation"
          onClick={() => setMobileOpen(false)}
        />
      ) : null}
      <div className="main-shell">
        <header className="topbar">
          <div className="breadcrumb">
            <button
              className="icon-button mobile-menu"
              aria-expanded={mobileOpen}
              aria-controls="workspace-navigation"
              aria-label="Open navigation"
              onClick={() => setMobileOpen(true)}
            >
              <Menu size={21} />
            </button>
            <span>Workspace</span>
            <ChevronRight size={14} />
            <strong>{view}</strong>
          </div>
          <div className="topbar-actions">
            <span className={`connection ${error ? "offline" : ""}`}>
              <span />
              {error
                ? "Connection issue"
                : lastSync
                  ? "Inventory connected"
                  : "Connecting…"}
            </span>
            <button
              className={`icon-button ${refreshing ? "spin" : ""}`}
              aria-label="Refresh inventory"
              onClick={reload}
              disabled={refreshing}
            >
              <RefreshCw size={17} />
            </button>
            <button
              className="notification-button icon-button"
              aria-label={`View ${alerts.length} stock alerts`}
              onClick={() => navigate("Stock Alerts")}
            >
              <Bell size={19} />
              {alerts.length ? <i /> : null}
            </button>
            <div className="topbar-divider" />
            <span className="avatar small">SA</span>
          </div>
        </header>
        <main id="main-content" tabIndex={-1}>
          <div className="page-heading">
            <div>
              <div className="eyebrow">
                SMART STORE OPTIMIZER <span className="eyebrow-dot">/</span>{" "}
                ADMIN DASHBOARD
              </div>
              <h1 id="page-title" tabIndex={-1}>
                {copy.title}
                <span className="heading-dot">.</span>
              </h1>
              <p>{copy.description}</p>
            </div>
            <div className="page-actions">
              <button
                className="button secondary"
                onClick={() => navigate("Analytics")}
              >
                <FlaskConical size={17} />
                Run simulation
              </button>
              <button
                className="button primary"
                onClick={() => setEditor(null)}
              >
                <Plus size={18} />
                Add product
              </button>
            </div>
          </div>
          {view === "Dashboard" && lastSync && products.length > 0 ? (
            <section className="welcome-banner">
              <div className="welcome-copy"><div className="eyebrow">YOUR STORE, AT A GLANCE</div><h2>A little clarity. A better day.</h2><p>{alerts.length ? `${alerts.length} product${alerts.length === 1 ? "" : "s"} could use a restock. Let’s keep your shelves ready for what’s next.` : "Your minimum stock levels are covered. Keep your catalog fresh and your shelves ready."}</p><button className="text-button" onClick={() => navigate(alerts.length ? "Stock Alerts" : "Inventory")}>{alerts.length ? "Review stock alerts" : "Manage inventory"}<ArrowRight size={17} /></button></div>
              <div className="welcome-art" aria-hidden="true"><div className="mini-icon blue"><Package size={30} /></div><div className="mini-icon mint"><CheckCircle2 size={27} /></div><div className="mini-icon peach"><BarChart3 size={27} /></div></div>
            </section>
          ) : null}
          {error ? (
            <div role="alert" className="error-banner">
              <TriangleAlert size={20} />
              <div>
                <strong>Inventory could not be refreshed</strong>
                <p>{error}</p>
              </div>
              <button className="button secondary" onClick={reload}>
                Retry
              </button>
            </div>
          ) : null}
          {view === "Dashboard" ||
          view === "Inventory" ||
          view === "Stock Alerts" ||
          view === "Analytics" ? (
            <div className="stats-grid">
              <div className="stat-card">
                <div>
                  <span>Total products</span>
                  <div className="stat-value">
                    {summary?.total_products ?? "—"}
                  </div>
                  <p>Products in your catalog</p>
                </div>
                <div className="mini-icon blue">
                  <Package size={21} />
                </div>
              </div>
              <div className="stat-card">
                <div>
                  <span>Inventory units</span>
                  <div className="stat-value">
                    {summary?.total_units ?? "—"}
                  </div>
                  <p>Units currently available</p>
                </div>
                <div className="mini-icon violet">
                  <Boxes size={22} />
                </div>
              </div>
              <div
                className={`stat-card ${alerts.length ? "attention-card" : ""}`}
              >
                <div>
                  <span>Low-stock products</span>
                  <div className="stat-value">
                    {summary?.low_stock_count ?? "—"}
                    <span className="stat-unit">
                      / {summary?.total_products ?? "—"}
                    </span>
                  </div>
                  <p>
                    {alerts.length ? (
                      <>
                        <span className="text-red">Needs your attention</span>
                        <ArrowUpRight size={13} />
                      </>
                    ) : (
                      summary?.total_products ? "All products meet minimum" : "Add products to track stock"
                    )}
                  </p>
                </div>
                <div className="mini-icon peach">
                  <TriangleAlert size={21} />
                </div>
              </div>
              <div className="stat-card">
                <div>
                  <span>Inventory value</span>
                  <div className="stat-value money">
                    {summary ? currency(summary.inventory_value) : "—"}
                  </div>
                  <p>Price × available quantity</p>
                </div>
                <div className="mini-icon mint">
                  <IndianRupee size={21} />
                </div>
              </div>
            </div>
          ) : null}
          {view === "Dashboard" ? (
            <>
              <div className={`dashboard-grid ${!products.length ? "empty-dashboard" : ""}`}>
                <div>{inventoryTable}</div>
                {products.length ? <div className="right-column">
                  <section className="card health-card">
                    <div className="card-heading">
                      <h2>Inventory health</h2>
                      <ShieldCheck size={18} className="muted" />
                    </div>
                    <div className="health-content">
                      <div
                        className="health-ring"
                        style={{
                          background: `conic-gradient(#3e73f4 ${health}%, #e9eff9 0)`,
                        }}
                      >
                        <div>
                          <strong>{health}%</strong>
                          <span>at minimum</span>
                        </div>
                      </div>
                      <div className="health-legend">
                        <div>
                          <span>
                            <i className="legend-dot blue-dot" />
                            At minimum
                          </span>
                          <strong>
                            {summary
                              ? summary.total_products - summary.low_stock_count
                              : "—"}
                          </strong>
                        </div>
                        <div>
                          <span>
                            <i className="legend-dot coral-dot" />
                            Low stock
                          </span>
                          <strong>{summary?.low_stock_count ?? "—"}</strong>
                        </div>
                        <p>Based on product thresholds</p>
                      </div>
                    </div>
                  </section>
                  <section className="card alerts-card">
                    <div className="card-heading">
                      <div className="title-with-icon">
                        <span className="alert-title-icon">
                          <Bell size={17} />
                        </span>
                        <h2>Needs attention</h2>
                      </div>
                      <span className="count-tag red-tag">{alerts.length}</span>
                    </div>
                    <p className="card-description">
                      A little restock goes a long way.
                    </p>
                    <div className="alert-list">
                      {alerts.slice(0, 3).map((product) => (
                        <button
                          className="alert-item"
                          key={product.id}
                          onClick={() => setRestocking(product)}
                        >
                          <div>
                            <strong>{product.name}</strong>
                            <span>
                              <b>{product.quantity} left</b>
                              <span className="separator">·</span>Min.{" "}
                              {product.min_threshold}
                            </span>
                          </div>
                          <span className="restock-pill">
                            +{product.restock_quantity} units
                            <ArrowUpRight size={12} />
                          </span>
                        </button>
                      ))}
                      {!alerts.length ? (
                        <div className="all-good">
                          <CheckCircle2 size={26} />
                          <strong>Minimum levels covered</strong>
                          <span>No products below their threshold.</span>
                        </div>
                      ) : null}
                    </div>
                    <button
                      className="card-bottom-link"
                      onClick={() => navigate("Stock Alerts")}
                    >
                      View all stock alerts <ArrowRight size={15} />
                    </button>
                  </section>
                </div> : null}
              </div>
              <div className="bottom-grid">
                <section className="card chart-card">
                  <div className="card-heading">
                    <div>
                      <h2>Stock by product</h2>
                      <p>
                        Available units compared with your minimum threshold.
                      </p>
                    </div>
                    <span className="snapshot-tag">
                      <span className="tiny-dot" />
                      Live snapshot
                    </span>
                  </div>
                  <StockChart products={products} />
                  <div className="chart-legend">
                    <span>
                      <i className="legend-dot blue-dot" />
                      Available stock
                    </span>
                    <span>
                      <i className="legend-dot coral-dot" />
                      Below threshold
                    </span>
                    <span>
                      <i className="legend-dot pale-dot" />
                      Minimum threshold
                    </span>
                  </div>
                </section>
                <section className="card activity-card">
                  <div className="card-heading">
                    <div>
                      <h2>Recent activity</h2>
                      <p>Your inventory’s latest changes.</p>
                    </div>
                    <ActivityIcon size={19} className="muted" />
                  </div>
                  <ActivityList activities={activities.slice(0, 3)} />
                  <button className="card-bottom-link" onClick={() => navigate("Activity")}>View activity history<ArrowRight size={15} /></button>
                </section>
              </div>
            </>
          ) : null}
          {view === "Inventory" ? inventoryTable : null}
          {view === "Stock Alerts" && !products.length ? inventoryTable : view === "Stock Alerts" ? (
            <section className="card full-alerts">
              <div className="card-heading">
                <div>
                  <h2>Restock recommendations</h2>
                  <p>
                    Suggested units bring each product back to its configured
                    minimum.
                  </p>
                </div>
                <span className="badge low">
                  {alerts.length} product{alerts.length === 1 ? "" : "s"} below
                  minimum
                </span>
              </div>
              {alerts.length ? (
                <div className="alert-grid">
                  {alerts.map((product) => (
                    <article className="alert-detail" key={product.id}>
                      <div className="alert-detail-heading">
                        <ProductIcon name={product.name} />
                        <Badge product={product} />
                      </div>
                      <h3>{product.name}</h3>
                      <div className="alert-numbers">
                        <div>
                          <span>Available</span>
                          <strong className="text-red">
                            {product.quantity}
                          </strong>
                        </div>
                        <div>
                          <span>Minimum</span>
                          <strong>{product.min_threshold}</strong>
                        </div>
                        <div>
                          <span>Restock</span>
                          <strong className="text-blue">
                            +{product.restock_quantity}
                          </strong>
                        </div>
                      </div>
                      <div className="severity-line">
                        <TriangleAlert size={15} />
                        {product.severity === "critical"
                          ? "Critical · no units available"
                          : "Warning · below minimum threshold"}
                      </div>
                      <button
                        className="button secondary"
                        onClick={() => setRestocking(product)}
                      >
                        <Plus size={17} />
                        Receive stock
                      </button>
                    </article>
                  ))}
                </div>
              ) : (
                <div className="empty-state">
                  <CheckCircle2 size={40} />
                  <h3>Minimum levels covered</h3>
                  <p>Every product meets its minimum threshold.</p>
                </div>
              )}
              <div className="info-note">
                <CircleHelp size={17} />
                <span>
                  A quantity equal to the threshold is sufficient stock.
                  Recommendations use your threshold settings and do not
                  forecast demand.
                </span>
              </div>
            </section>
          ) : null}
          {view === "Analytics" && !products.length ? inventoryTable : view === "Analytics" ? (
            <div className="analytics-content">
              <section className="card chart-card">
                <div className="card-heading">
                  <div>
                    <h2>Available stock & minimum thresholds</h2>
                    <p>Compare all products using your current inventory.</p>
                  </div>
                  <span className="snapshot-tag">Live snapshot</span>
                </div>
                <StockChart products={products} />
                <div className="chart-legend">
                  <span>
                    <i className="legend-dot blue-dot" />
                    Available stock
                  </span>
                  <span>
                    <i className="legend-dot coral-dot" />
                    Below threshold
                  </span>
                  <span>
                    <i className="legend-dot pale-dot" />
                    Minimum threshold
                  </span>
                </div>
              </section>
              <Simulator products={products} />
            </div>
          ) : null}
          {view === "Activity" ? <section className="card activity-card"><div className="card-heading"><div><h2>Inventory activity</h2><p>Your latest 100 saved changes, most recent first.</p></div><ActivityIcon size={22} className="muted" /></div><div className="activity-toolbar"><select aria-label="Filter activity" value={activityFilter} onChange={(event) => setActivityFilter(event.target.value)}><option value="all">All activity</option><option value="created">Products added</option><option value="updated">Products edited</option><option value="restocked">Stock received</option><option value="deleted">Products removed</option></select></div><ActivityList filtered={activityFilter !== "all"} activities={activities.filter((activity) => activityFilter === "all" || activity.action === activityFilter)} /></section> : null}
          {view === "System Architecture" ? <Architecture /> : null}
          {view === "Future Innovations" ? <Innovations /> : null}
          <footer className="page-footer">
            <span>
              <Layers3 size={14} />
              Smart Store Optimizer <span>·</span> Working MVP
            </span>
            <span>
              {lastSync
                ? `Last synced ${lastSync.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}`
                : "Waiting for inventory service"}
              <span>·</span>Group 1905
            </span>
          </footer>
        </main>
      </div>
      </div>
      {restocking ? <RestockForm product={restocking} onClose={() => setRestocking(null)} onSave={restockProduct} /> : null}
      {editor !== undefined ? (
        <ProductForm
          product={editor}
          onClose={() => setEditor(undefined)}
          onSave={saveProduct}
        />
      ) : null}
      {deleting ? (
        <Modal
          title="Delete this product?"
          description="This will remove the product from your inventory."
          onClose={() => {
            if (!deletePending) setDeleting(null);
          }}
        >
          <div className="delete-product">
            <ProductIcon name={deleting.name} />
            <div>
              <strong>{deleting.name}</strong>
              <p>
                {deleting.quantity} units · {currency(deleting.inventory_value)}{" "}
                inventory value
              </p>
            </div>
          </div>
          <div className="info-note">
            <TriangleAlert size={17} />
            <span>
              This action cannot be undone. The deletion is recorded in activity
              history.
            </span>
          </div>
          {deleteError ? (
            <div role="alert" className="form-error">
              {deleteError}
            </div>
          ) : null}
          <div className="modal-actions">
            <button
              className="button secondary"
              disabled={deletePending}
              onClick={() => setDeleting(null)}
            >
              Keep product
            </button>
            <button
              className="button danger"
              onClick={deleteProduct}
              disabled={deletePending}
            >
              {deletePending ? (
                <LoaderCircle size={16} className="spin" />
              ) : (
                <Trash2 size={16} />
              )}
              Delete product
            </button>
          </div>
        </Modal>
      ) : null}
      {toast ? (
        <div className="toast" role="status">
          <CheckCircle2 size={19} />
          <span>{toast}</span>
          <button
            className="icon-button"
            aria-label="Dismiss notification"
            onClick={() => setToast("")}
          >
            <X size={16} />
          </button>
        </div>
      ) : null}
    </div>
  );
}

