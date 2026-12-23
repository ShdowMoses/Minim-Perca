import type { Metadata } from "next";
import "./globals.css";
import { AppHeader } from "@/components/app-header";

export const metadata: Metadata = {
  title: "Minim Perca",
  description: "Agen AI untuk menekan sisa kain di konveksi kecil",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="id">
      <body className="min-h-screen bg-neutral-100 text-neutral-900">
        <AppHeader />
        {children}
      </body>
    </html>
  );
}
