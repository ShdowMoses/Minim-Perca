import Link from "next/link";
import { Suspense } from "react";
import { NavActive } from "./nav-active";

const NAV_ITEMS = [
  { href: "/pesanan/baru", label: "Pesanan baru", ready: true },
  { href: "/rencana", label: "Rencana produksi", ready: false },
  { href: "/pembelian", label: "Pembelian", ready: false },
  { href: "/perca", label: "Papan Perca", ready: false },
  { href: "/dashboard", label: "Dashboard", ready: false },
];

export function AppHeader() {
  return (
    <header className="border-b border-neutral-200 bg-white">
      <div className="mx-auto flex max-w-6xl flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:gap-8">
        <Link href="/" className="text-base font-semibold text-neutral-900">
          MinimPerca
        </Link>
        <nav className="-mx-4 overflow-x-auto px-4 sm:mx-0 sm:px-0">
          <ul className="flex gap-5 whitespace-nowrap text-sm">
            {NAV_ITEMS.map((item) =>
              item.ready ? (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    className="text-neutral-600 hover:text-neutral-900 has-data-active:font-medium has-data-active:text-blue-700"
                  >
                    {item.label}
                    <Suspense fallback={null}>
                      <NavActive href={item.href} />
                    </Suspense>
                  </Link>
                </li>
              ) : (
                <li key={item.href}>
                  <span
                    aria-disabled="true"
                    title="Belum tersedia"
                    className="cursor-not-allowed text-neutral-400"
                  >
                    {item.label}
                  </span>
                </li>
              ),
            )}
          </ul>
        </nav>
      </div>
    </header>
  );
}
