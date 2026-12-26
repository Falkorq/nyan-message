import { useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

const LEGACY_HASHES: Record<string, string> = {
  '#chats': '/chats',
  '#archive': '/archive',
  '#analytics': '/analytics',
  '#settings': '/settings',
  '#info': '/info',
};

export function legacyHashTarget(hash: string): string | null {
  return LEGACY_HASHES[hash] || null;
}

export function LegacyHashRedirect() {
  const location = useLocation();
  const navigate = useNavigate();
  useEffect(() => {
    const target = legacyHashTarget(location.hash);
    if (target && location.pathname !== target) navigate(target, { replace: true });
  }, [location.hash, location.pathname, navigate]);
  return null;
}
