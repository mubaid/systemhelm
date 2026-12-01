import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { AuthProvider } from './contexts/AuthContext'
import ProtectedRoute from './components/ProtectedRoute'
import Layout from './components/Layout'
import LoginPage from './pages/LoginPage'
import DashboardPage from './pages/DashboardPage'
import ServicesPage from './pages/ServicesPage'
import ProcessesPage from './pages/ProcessesPage'
import AptPage from './pages/AptPage'
import CronPage from './pages/CronPage'
import StoragePage from './pages/StoragePage'
import UsersPage from './pages/UsersPage'
import TerminalPage from './pages/TerminalPage'
import LogsPage from './pages/LogsPage'
import TimersPage from './pages/TimersPage'
import FirewallPage from './pages/FirewallPage'
import FileManagerPage from './pages/FileManagerPage'
import DockerPage from './pages/DockerPage'
import WireGuardPage from './pages/WireGuardPage'
import AppsPage from './pages/AppsPage'
import AppStorePage from './pages/AppStorePage'
import CustomScriptsPage from './pages/CustomScriptsPage'
import HomePage from './pages/HomePage'
import SSHKeysPage from './pages/SSHKeysPage'
import SecurityPage from './pages/SecurityPage'
import DebInstallerPage from './pages/DebInstallerPage'
import SettingsPage from './pages/SettingsPage'

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route element={<ProtectedRoute><Layout /></ProtectedRoute>}>
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/" element={<HomePage />} />
            <Route path="/services" element={<ServicesPage />} />
            <Route path="/processes" element={<ProcessesPage />} />
            <Route path="/apt" element={<AptPage />} />
            <Route path="/cron" element={<CronPage />} />
            <Route path="/storage" element={<StoragePage />} />
            <Route path="/users" element={<UsersPage />} />
            <Route path="/logs" element={<LogsPage />} />
            <Route path="/timers" element={<TimersPage />} />
            <Route path="/firewall" element={<FirewallPage />} />
            <Route path="/files" element={<FileManagerPage />} />
            <Route path="/terminal" element={<TerminalPage />} />
            <Route path="/docker" element={<DockerPage />} />
            <Route path="/wireguard" element={<WireGuardPage />} />
            <Route path="/apps" element={<AppsPage />} />
            <Route path="/store" element={<AppStorePage />} />
<Route path="/scripts" element={<CustomScriptsPage />} />
             <Route path="/ssh-keys" element={<SSHKeysPage />} />
             <Route path="/security" element={<SecurityPage />} />
<Route path="/deb-installer" element={<DebInstallerPage />} />
            <Route path="/settings" element={<SettingsPage />} />
           </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  )
}
