"use client";

import { usePathname } from "next/navigation";

export function NavActive({ href }: { href: string }) {
  const pathname = usePathname();
  const active = pathname === href || pathname.startsWith(`${href}/`);
  return active ? <span data-active aria-hidden="true" /> : null;
}
