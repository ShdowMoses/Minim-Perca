import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Minim Perca",
  description: "Agen AI untuk menekan sisa kain di konveksi kecil",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="id">
      <body>{children}</body>
    </html>
  );
}
