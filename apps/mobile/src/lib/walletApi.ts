import { api } from "../api";
import { capture } from "./analytics";
import type { WalletSnapshot } from "./economy";

export type HintSpend = WalletSnapshot & { free: boolean; coinsSpent: number };

export function fetchWallet() {
  return api<WalletSnapshot>("/v1/me/wallet");
}

export function claimStreak(body: { migrateCount?: number; migrateDate?: string }) {
  return api<WalletSnapshot>("/v1/me/streak/claim", {
    method: "POST",
    body: JSON.stringify({
      migrateCount: body.migrateCount,
      migrateDate: body.migrateDate,
    }),
  });
}

export function spendHint(engine: string, hintId: string, idempotencyKey: string) {
  return api<HintSpend>("/v1/me/hints/spend", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ engine, hintId }),
  });
}

export function buyFreeze(idempotencyKey: string) {
  return api<WalletSnapshot>("/v1/me/streak/freeze", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
  });
}

export function repairStreak(idempotencyKey: string) {
  return api<WalletSnapshot>("/v1/me/streak/repair", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
  });
}

export async function syncPurchase(
  productId: string,
  transactionId: string,
  meta?: { revenue?: number; currency?: string },
): Promise<WalletSnapshot> {
  const wallet = await api<WalletSnapshot>("/v1/me/purchases/sync", {
    method: "POST",
    body: JSON.stringify({ productId, transactionId }),
  });
  capture("coin_purchase_completed", {
    product_id: productId,
    revenue: meta?.revenue ?? null,
    currency: meta?.currency ?? null,
  });
  return wallet;
}
