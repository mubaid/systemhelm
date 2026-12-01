import { useState, useEffect } from 'react'
import { api } from '../lib/api'
import type { SecurityScanReport } from '../types/api'
import { PageHeader, Alert, Spinner, EmptyState, getErrorDetail } from '../components/ui'
import { ShieldAlert, Shield, AlertTriangle, Info, CheckCircle2, RefreshCw, Activity, Loader2 } from 'lucide-react'

export default function SecurityPage() {
  const [report, setReport] = useState<SecurityScanReport | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const runScan = async () => {
    setLoading(true)
    setError('')
    try {
      const { data } = await api.get<SecurityScanReport>('/security/scan')
      setReport(data)
    } catch (err: unknown) {
      setError(getErrorDetail(err, 'Failed to run security scan'))
    } finally {
      setLoading(false)
    }
  }

  // Load once on mount if we want, or wait for user to click
  // For security scan, maybe wait for user click is better, but we can do a quick initial scan
  useEffect(() => {
    runScan()
  }, [])

  const getSeverityColor = (severity: string) => {
    switch (severity) {
      case 'critical': return 'text-red-500 bg-red-500/10 border-red-500/20'
      case 'high': return 'text-orange-500 bg-orange-500/10 border-orange-500/20'
      case 'medium': return 'text-yellow-500 bg-yellow-500/10 border-yellow-500/20'
      case 'low': return 'text-blue-500 bg-blue-500/10 border-blue-500/20'
      case 'info': return 'text-gray-400 bg-gray-500/10 border-gray-500/20'
      default: return 'text-gray-500 bg-gray-500/10 border-gray-500/20'
    }
  }

  const getSeverityIcon = (severity: string) => {
    switch (severity) {
      case 'critical':
      case 'high': return <ShieldAlert className="w-5 h-5" />
      case 'medium': return <AlertTriangle className="w-5 h-5" />
      case 'low': return <Activity className="w-5 h-5" />
      case 'info': return <Info className="w-5 h-5" />
      default: return <Info className="w-5 h-5" />
    }
  }

  const getStatusDisplay = (status: string) => {
    switch (status) {
      case 'pass': return { icon: CheckCircle2, color: 'text-emerald-500', bg: 'bg-emerald-500/10', text: 'Good' }
      case 'warning': return { icon: AlertTriangle, color: 'text-yellow-500', bg: 'bg-yellow-500/10', text: 'Needs Attention' }
      case 'fail': return { icon: ShieldAlert, color: 'text-red-500', bg: 'bg-red-500/10', text: 'Vulnerable' }
      default: return { icon: Shield, color: 'text-gray-500', bg: 'bg-gray-500/10', text: 'Unknown' }
    }
  }

  return (
    <div className="p-4 lg:p-8 max-w-6xl mx-auto space-y-6">
      <PageHeader
        icon={<Shield className="w-6 h-6 text-indigo-400" />}
        title="Security Audit"
        subtitle="Scan system for open ports, weak configs, and missing updates."
        actions={
          <button
            onClick={runScan}
            disabled={loading}
            className="flex items-center gap-2 px-4 py-2 bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white rounded-lg font-medium transition-colors"
          >
            {loading ? <Loader2 className="w-5 h-5 animate-spin" /> : <RefreshCw className="w-5 h-5" />}
            {loading ? 'Scanning...' : 'Run Scan'}
          </button>
        }
      />

      {error && <Alert variant="error" message={error} onDismiss={() => setError('')} />}

      {loading && !report && (
        <div className="bg-gray-900 border border-gray-800 rounded-xl">
          <Spinner label="Analyzing System Security — checking firewall, open ports, SSH config, and system updates..." />
        </div>
      )}

      {!loading && report && (
        <div className="space-y-6 animate-in fade-in duration-500">
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            <div className="md:col-span-1 bg-gray-900 border border-gray-800 rounded-xl p-6 flex flex-col items-center justify-center text-center">
              {(() => {
                const statusInfo = getStatusDisplay(report.summary.status)
                const StatusIcon = statusInfo.icon
                return (
                  <>
                    <div className={`w-16 h-16 rounded-full flex items-center justify-center mb-4 ${statusInfo.bg}`}>
                      <StatusIcon className={`w-8 h-8 ${statusInfo.color}`} />
                    </div>
                    <h2 className="text-xl font-bold text-white mb-1">System Status</h2>
                    <span className={`px-3 py-1 rounded-full text-sm font-medium ${statusInfo.bg} ${statusInfo.color}`}>
                      {statusInfo.text}
                    </span>
                  </>
                )
              })()}
            </div>
            
            <div className="md:col-span-3 bg-gray-900 border border-gray-800 rounded-xl p-6">
              <h3 className="text-lg font-medium text-white mb-4">Issues Found</h3>
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-4">
                {[
                  { label: 'Critical', count: report.summary.severity_counts.critical, color: 'text-red-500' },
                  { label: 'High', count: report.summary.severity_counts.high, color: 'text-orange-500' },
                  { label: 'Medium', count: report.summary.severity_counts.medium, color: 'text-yellow-500' },
                  { label: 'Low', count: report.summary.severity_counts.low, color: 'text-blue-500' },
                  { label: 'Info', count: report.summary.severity_counts.info, color: 'text-gray-400' },
                ].map((item) => (
                  <div key={item.label} className="bg-gray-950 border border-gray-800 rounded-lg p-4 flex flex-col items-center justify-center">
                    <span className={`text-3xl font-bold ${item.count > 0 ? item.color : 'text-gray-600'}`}>
                      {item.count}
                    </span>
                    <span className="text-sm text-gray-400 mt-1">{item.label}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
            <div className="px-6 py-4 border-b border-gray-800 flex justify-between items-center bg-gray-800/50">
              <h2 className="text-lg font-medium text-white flex items-center gap-2">
                <AlertTriangle className="w-5 h-5 text-gray-400" />
                Detailed Report
              </h2>
              <span className="text-sm text-gray-400">{report.issues.length} total findings</span>
            </div>
            
            {report.issues.length === 0 ? (
              <EmptyState
                icon={<CheckCircle2 className="w-12 h-12" />}
                title="No security issues found. Great job!"
              />
            ) : (
              <div className="divide-y divide-gray-800">
                {report.issues.sort((a, b) => {
                  const severityOrder = { critical: 0, high: 1, medium: 2, low: 3, info: 4 }
                  return severityOrder[a.severity] - severityOrder[b.severity]
                }).map((issue) => (
                  <div key={issue.id} className="p-6 hover:bg-gray-800/50 transition-colors flex flex-col sm:flex-row gap-4">
                    <div className="flex-shrink-0">
                      <div className={`w-10 h-10 rounded-lg border flex items-center justify-center ${getSeverityColor(issue.severity)}`}>
                        {getSeverityIcon(issue.severity)}
                      </div>
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-3 mb-1">
                        <h4 className="text-base font-medium text-white truncate">{issue.description}</h4>
                        <span className="text-xs font-medium px-2 py-0.5 rounded-full bg-gray-800 text-gray-300 border border-gray-700">
                          {issue.type}
                        </span>
                        {issue.id.startsWith('lynis_') && (
                          <span className="text-xs font-medium px-2 py-0.5 rounded-full bg-blue-500/10 text-blue-400 border border-blue-500/20">
                            Lynis
                          </span>
                        )}
                      </div>
                      {issue.id.startsWith('lynis_') ? (
                        <div className="bg-blue-500/5 border border-blue-500/10 rounded-lg p-4 mb-3">
                          <h5 className="text-sm font-medium text-blue-400 mb-2 flex items-center gap-2">
                            <Info className="w-4 h-4" />
                            How to Fix
                          </h5>
                          <p className="text-sm text-gray-300 leading-relaxed whitespace-pre-line">
                            {issue.details}
                          </p>
                        </div>
                      ) : (
                        <p className="text-sm text-gray-400 mb-3">{issue.details}</p>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
