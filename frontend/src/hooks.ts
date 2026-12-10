import { useQuery } from "@tanstack/react-query";
import { api, type Merchant, type PublicConfig } from "./api";

export const POLL_MS = 3000;

export function useMe() {
  return useQuery({ queryKey: ["me"], queryFn: () => api<Merchant>("/api/auth/me"), staleTime: 60_000 });
}

export function useConfig() {
  return useQuery({
    queryKey: ["config"],
    queryFn: () => api<PublicConfig>("/api/config"),
    staleTime: Infinity,
  });
}
