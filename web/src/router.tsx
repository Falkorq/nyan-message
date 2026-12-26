import type { ReactNode } from 'react';
import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { AppShell } from './components/AppShell';
import { legacyHashTarget } from './components/LegacyHashRedirect';
import { currentPathWithSearch, loginPath, useAuth } from './api/auth';
import { LoginPage } from './screens/LoginPage';
import { ChatsPage } from './screens/ChatsPage';
import { ChatDetailPage } from './screens/ChatDetailPage';
import { AnalyticsPage } from './screens/AnalyticsPage';
import { ArchivePage } from './screens/ArchivePage';
import { ArchiveChatPage } from './screens/ArchiveChatPage';
import { CardsPage } from './screens/CardsPage';
import { SettingsPage } from './screens/SettingsPage';
import { InfoPage } from './screens/InfoPage';

function LoadingScreen() {
  return (
    <div role="status" aria-label="Загружаем" style={{ display: 'grid', placeItems: 'center', minHeight: '100vh' }}>
      <img src="/nyan-icon.webp" alt="" width={48} height={48} />
    </div>
  );
}

export function RequireAuth({ children }: { children: ReactNode }) {
  const { me, loading } = useAuth();
  const location = useLocation();
  if (loading) return <LoadingScreen />;
  if (!me?.authenticated) {
    return <Navigate to={loginPath(currentPathWithSearch(location))} replace />;
  }
  return <>{children}</>;
}

function HomeRedirect() {
  const location = useLocation();
  const target = legacyHashTarget(location.hash) || '/chats';
  return <Navigate to={target} replace />;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireAuth><AppShell /></RequireAuth>}>
        <Route path="/" element={<HomeRedirect />} />
        <Route path="/chats" element={<ChatsPage />} />
        <Route path="/chats/:chatId" element={<ChatDetailPage />} />
        <Route path="/archive" element={<ArchivePage />} />
        <Route path="/archive/:chatId" element={<ArchiveChatPage />} />
        <Route path="/analytics" element={<AnalyticsPage />} />
        <Route path="/cards" element={<CardsPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/settings/:panel" element={<SettingsPage />} />
        <Route path="/info" element={<InfoPage />} />
        <Route path="*" element={<Navigate to="/chats" replace />} />
      </Route>
    </Routes>
  );
}
