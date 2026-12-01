import { useState } from 'react'
import { Outlet, NavLink, useNavigate } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'
import { LayoutDashboard, Server, Cpu, Package, LogOut, Menu, X, Calendar, HardDrive, Users, Terminal, FileText, Clock, Shield, FolderOpen, Container, GlobeLock, Grid3x3, ShoppingBag, Code, Home, Key, ShieldCheck, PackagePlus, Settings } from 'lucide-react'

const navItems = [
  { to: '/', label: 'Home', icon: Home },
  { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/services', label: 'Services', icon: Server },
  { to: '/processes', label: 'Processes', icon: Cpu },
  { to: '/apt', label: 'Updates', icon: Package },
  { to: '/deb-installer', label: '.deb Installer', icon: PackagePlus },
  { to: '/cron', label: 'Cron Jobs', icon: Calendar },
  { to: '/storage', label: 'Storage', icon: HardDrive },
  { to: '/users', label: 'Users', icon: Users },
  { to: '/logs', label: 'Logs', icon: FileText },
  { to: '/timers', label: 'Timers', icon: Clock },
  { to: '/firewall', label: 'Firewall', icon: Shield },
  { to: '/files', label: 'Files', icon: FolderOpen },
  { to: '/terminal', label: 'Terminal', icon: Terminal },
  { to: '/docker', label: 'Docker', icon: Container },
  { to: '/wireguard', label: 'WireGuard', icon: GlobeLock },
  { to: '/store', label: 'Store', icon: ShoppingBag },
  { to: '/apps', label: 'Apps', icon: Grid3x3 },
  { to: '/scripts', label: 'Scripts', icon: Code },
  { to: '/ssh-keys', label: 'SSH Keys', icon: Key },
  { to: '/security', label: 'Security', icon: ShieldCheck },
  { to: '/settings', label: 'Settings', icon: Settings },
]

export default function Layout() {
  const { user, logout } = useAuth()
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const navigate = useNavigate()

  const handleLogout = () => {
    logout()
    navigate('/login')
  }

  return (
    <div className="min-h-screen bg-gray-950 flex">
      {sidebarOpen && (
        <div className="fixed inset-0 bg-black/50 z-30 lg:hidden" onClick={() => setSidebarOpen(false)} />
      )}
      <aside className={`fixed lg:static inset-y-0 left-0 z-40 w-64 bg-gray-900 border-r border-gray-800 overflow-y-auto transform transition-transform duration-200 lg:translate-x-0 ${sidebarOpen ? 'translate-x-0' : '-translate-x-full'}`}>
        <div className="flex items-center justify-between h-16 px-4 border-b border-gray-800">
          <span className="text-lg font-bold text-white">SystemHelm</span>
          <button className="lg:hidden text-gray-400" onClick={() => setSidebarOpen(false)}><X size={20} /></button>
        </div>
        <nav className="p-3 space-y-1">
          {navItems.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} onClick={() => setSidebarOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${isActive ? 'bg-blue-600/20 text-blue-400' : 'text-gray-300 hover:bg-gray-800 hover:text-white'}`
              }>
              <Icon size={18} />
              {label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-16 bg-gray-900 border-b border-gray-800 flex items-center justify-between px-4 lg:px-6">
          <button className="lg:hidden text-gray-400" onClick={() => setSidebarOpen(true)}><Menu size={20} /></button>
          <div className="flex-1" />
          <div className="flex items-center gap-3">
            <span className="text-sm text-gray-400">{user}</span>
            <button onClick={handleLogout} className="p-2 text-gray-400 hover:text-white hover:bg-gray-800 rounded-lg transition-colors" title="Logout">
              <LogOut size={18} />
            </button>
          </div>
        </header>
        <main className="flex-1 overflow-auto">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
