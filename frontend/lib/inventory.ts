export type Product = {
  id: number;
  name: string;
  price: number;
  quantity: number;
  min_threshold: number;
  status: "LOW STOCK" | "SUFFICIENT STOCK";
  restock_quantity: number;
  severity: "critical" | "warning" | "healthy";
  inventory_value: number;
};
export type ProductInput = Pick<
  Product,
  "name" | "price" | "quantity" | "min_threshold"
>;
export type Summary = {
  total_products: number;
  total_units: number;
  low_stock_count: number;
  healthy_count: number;
  inventory_value: number;
};
export type Activity = {
  id: number;
  product_id: number | null;
  product_name: string;
  action: string;
  details: string;
  created_at: string;
};
export type SimulationProduct = Product & {
  projected_quantity: number;
  projected_status: Product["status"];
  projected_restock_quantity: number;
  projected_severity: Product["severity"];
  sales_quantity: number;
  unmet_demand: number;
};
export type Simulation = {
  simulation: true;
  products: SimulationProduct[];
  low_stock_count: number;
  total_remaining_units: number;
};

export const currency = (value: number) =>
  new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(value);

export function filterProducts(
  products: Product[],
  query: string,
  filter: string,
) {
  const normalized = query.trim().toLowerCase();
  return products.filter(
    (product) =>
      (product.name.toLowerCase().includes(normalized) ||
        `sku-${String(product.id).padStart(3, "0")}`.includes(normalized)) &&
      (filter === "all" ||
        (filter === "out" ? product.quantity === 0 : filter === "low"
          ? product.status === "LOW STOCK"
          : product.quantity > 0 && product.status === "SUFFICIENT STOCK")),
  );
}

export function sortProducts(products: Product[], sort: string): Product[] {
  return [...products].sort((a, b) =>
    sort === "name" ? a.name.localeCompare(b.name) || a.id - b.id :
    sort === "stock" ? a.quantity - b.quantity || a.id - b.id :
    sort === "value" ? b.inventory_value - a.inventory_value || a.id - b.id :
    b.id - a.id,
  );
}

export function validateProduct(input: ProductInput): string | null {
  if (!input.name.trim()) return "Please enter a product name.";
  if (input.name.trim().length > 120)
    return "Product name must be 120 characters or fewer.";
  if (/[\u0000-\u001f\u007f]/.test(input.name))
    return "Product names cannot contain control characters.";
  if (!Number.isFinite(input.price) || input.price < 0)
    return "Price must be zero or greater.";
  if (!Number.isInteger(input.quantity) || input.quantity < 0)
    return "Quantity must be a whole number of zero or greater.";
  if (!Number.isInteger(input.min_threshold) || input.min_threshold < 0)
    return "Threshold must be a whole number of zero or greater.";
  if (input.price > 10_000_000) return "Price must be ₹1,00,00,000 or less.";
  if (input.quantity > 1_000_000) return "Quantity must be 10,00,000 or less.";
  if (input.min_threshold > 1_000_000) return "Threshold must be 10,00,000 or less.";
  return null;
}

export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(`/api${path}`, {
    cache: "no-store",
    ...options,
    headers: { "Content-Type": "application/json", ...options.headers },
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    const message =
      typeof data?.detail === "string"
        ? data.detail
        : Array.isArray(data?.detail)
          ? data.detail.map((item: { msg: string }) => item.msg).join(". ")
          : "Could not reach the inventory service. Check that the Python backend is running.";
    throw new Error(message);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

// Prefix spreadsheet formulas before quoting cells in user-downloadable CSV files.
export function csvCell(value: string | number): string {
  const raw = String(value);
  const safe = /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw;
  return `"${safe.replaceAll('"', '""')}"`;
}
