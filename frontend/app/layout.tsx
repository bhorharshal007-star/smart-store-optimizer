import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Smart Store Optimizer — Admin Dashboard",
  description:
    "Inventory management, real Python stock alerts and transparent retail analytics.",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
