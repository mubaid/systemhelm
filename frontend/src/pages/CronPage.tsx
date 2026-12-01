import { useState, useEffect, useCallback } from 'react'
import { getCronJobs, createCronJob, updateCronJob, deleteCronJob, toggleCronJob, runCronJob } from '../lib/api'
import type { CronEntry, CronCreateRequest, CronRunResult } from '../types/api'
import { Plus, Edit2, Trash2, ToggleLeft, ToggleRight, X, Loader2, CheckCircle2, AlertCircle, Calendar, Play } from 'lucide-react'
import { formatCron } from '../lib/cronParser'

type PresetType = 'custom' | 'hourly' | 'daily' | 'weekly' | 'monthly'

export default function CronPage() {
  const [jobs, setJobs] = useState<CronEntry[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [actionLoading, setActionLoading] = useState(false)
  const [runningIndex, setRunningIndex] = useState<number | null>(null)
  const [runResult, setRunResult] = useState<{ index: number; result: CronRunResult } | null>(null)
  const [showForm, setShowForm] = useState(false)
  const [editingIndex, setEditingIndex] = useState<number | null>(null)
  const [form, setForm] = useState<CronCreateRequest>({ minute: '*', hour: '*', day: '*', month: '*', weekday: '*', command: '', comment: '' })

  const [preset, setPreset] = useState<PresetType>('custom')
  const [presetTime, setPresetTime] = useState('00:00')
  const [presetDay, setPresetDay] = useState('1')
  const [presetWeekday, setPresetWeekday] = useState('1')

  const fetchJobs = useCallback(async () => {
    try {
      const data = await getCronJobs()
      setJobs(data)
      setError(null)
    } catch {
      setError('Failed to load cron jobs')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { document.title = 'SystemHelm - Cron Jobs' }, [])
  useEffect(() => { fetchJobs() }, [fetchJobs])

  const analyzeAndSetPreset = (f: CronCreateRequest) => {
    const isNum = (v: string) => /^\d+$/.test(v)
    const isAny = (v: string) => v === '*'
    
    if (isNum(f.minute) && isAny(f.hour) && isAny(f.day) && isAny(f.month) && isAny(f.weekday)) {
      setPreset('hourly')
      setPresetTime(`00:${f.minute.padStart(2, '0')}`)
    } else if (isNum(f.minute) && isNum(f.hour) && isAny(f.day) && isAny(f.month) && isAny(f.weekday)) {
      setPreset('daily')
      setPresetTime(`${f.hour.padStart(2, '0')}:${f.minute.padStart(2, '0')}`)
    } else if (isNum(f.minute) && isNum(f.hour) && isAny(f.day) && isAny(f.month) && isNum(f.weekday)) {
      setPreset('weekly')
      setPresetTime(`${f.hour.padStart(2, '0')}:${f.minute.padStart(2, '0')}`)
      setPresetWeekday(f.weekday)
    } else if (isNum(f.minute) && isNum(f.hour) && isNum(f.day) && isAny(f.month) && isAny(f.weekday)) {
      setPreset('monthly')
      setPresetTime(`${f.hour.padStart(2, '0')}:${f.minute.padStart(2, '0')}`)
      setPresetDay(f.day)
    } else {
      setPreset('custom')
    }
  }

  const openAdd = () => {
    const defaultForm = { minute: '0', hour: '0', day: '*', month: '*', weekday: '*', command: '', comment: '' }
    setEditingIndex(null)
    setForm(defaultForm)
    analyzeAndSetPreset(defaultForm)
    setShowForm(true)
  }

  const openEdit = (job: CronEntry) => {
    setEditingIndex(job.index)
    const jobForm = { minute: job.minute, hour: job.hour, day: job.day, month: job.month, weekday: job.weekday, command: job.command, comment: job.comment }
    setForm(jobForm)
    analyzeAndSetPreset(jobForm)
    setShowForm(true)
  }

  const handlePresetChange = (newPreset: PresetType) => {
    setPreset(newPreset)
    const [h, m] = presetTime.split(':').map(x => parseInt(x, 10).toString()) || ['0', '0']
    if (newPreset === 'hourly') {
      setForm({ ...form, minute: m, hour: '*', day: '*', month: '*', weekday: '*' })
    } else if (newPreset === 'daily') {
      setForm({ ...form, minute: m, hour: h, day: '*', month: '*', weekday: '*' })
    } else if (newPreset === 'weekly') {
      setForm({ ...form, minute: m, hour: h, day: '*', month: '*', weekday: presetWeekday })
    } else if (newPreset === 'monthly') {
      setForm({ ...form, minute: m, hour: h, day: presetDay, month: '*', weekday: '*' })
    }
  }

  const handleTimeChange = (timeStr: string) => {
    setPresetTime(timeStr)
    const [h, m] = timeStr.split(':').map(x => parseInt(x, 10).toString())
    if (preset === 'hourly') {
      setForm({ ...form, minute: m })
    } else if (preset === 'daily' || preset === 'weekly' || preset === 'monthly') {
      setForm({ ...form, minute: m, hour: h })
    }
  }

  const handleDayChange = (dayStr: string) => {
    setPresetDay(dayStr)
    if (preset === 'monthly') setForm({ ...form, day: dayStr })
  }

  const handleWeekdayChange = (weekdayStr: string) => {
    setPresetWeekday(weekdayStr)
    if (preset === 'weekly') setForm({ ...form, weekday: weekdayStr })
  }

  const handleSubmit = async () => {
    if (!form.command.trim()) return
    setActionLoading(true)
    try {
      if (editingIndex !== null) {
        await updateCronJob(editingIndex, form)
        setSuccess('Cron job updated')
      } else {
        await createCronJob(form)
        setSuccess('Cron job created')
      }
      setShowForm(false)
      await fetchJobs()
    } catch (e: unknown) {
      setError(e instanceof Error && (e as { response?: { data?: { detail?: string } } }).response?.data?.detail || `Failed to ${editingIndex !== null ? 'update' : 'create'} cron job`)
    } finally {
      setActionLoading(false)
    }
  }

  const handleToggle = async (job: CronEntry) => {
    setActionLoading(true)
    try {
      await toggleCronJob(job.index, !job.enabled)
      await fetchJobs()
    } catch {
      setError(`Failed to ${job.enabled ? 'disable' : 'enable'} job`)
    } finally {
      setActionLoading(false)
    }
  }

  const handleDelete = async (index: number) => {
    setActionLoading(true)
    try {
      await deleteCronJob(index)
      setSuccess('Cron job deleted')
      await fetchJobs()
    } catch {
      setError('Failed to delete cron job')
    } finally {
      setActionLoading(false)
    }
  }

  const handleRun = async (job: CronEntry) => {
    setRunningIndex(job.index)
    setRunResult(null)
    setError(null)
    setSuccess(null)
    try {
      const result = await runCronJob(job.index)
      setRunResult({ index: job.index, result })
      if (result.returncode === 0) {
        setSuccess(`Job #${job.index} completed successfully in ${result.duration_ms.toFixed(0)}ms`)
      } else {
        setError(`Job #${job.index} finished with exit code ${result.returncode}`)
      }
    } catch (e: unknown) {
      const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      setError(detail || `Failed to run job #${job.index}`)
    } finally {
      setRunningIndex(null)
    }
  }

  const dismissMsg = () => { setError(null); setSuccess(null) }
  const dismissRun = () => setRunResult(null)

  if (loading) return <div className="p-6"><div className="animate-pulse h-96 bg-gray-800 rounded-xl" /></div>

  return (
    <div className="p-6 space-y-6 max-w-7xl mx-auto">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2">
            <Calendar className="text-blue-500" />
            Cron Jobs
          </h1>
          <p className="text-gray-400 mt-1">Schedule commands to run automatically.</p>
        </div>
        <button onClick={openAdd} disabled={actionLoading}
          className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white font-medium rounded-lg transition-colors disabled:opacity-50">
          <Plus size={18} /> Add Job
        </button>
      </div>

      {error && <div className="bg-red-900/30 border border-red-800 rounded-xl p-4 text-red-400 flex items-center gap-3"><AlertCircle size={18} className="shrink-0" /><span>{error}</span><button onClick={dismissMsg} className="ml-auto text-red-400 hover:text-red-300"><X size={18} /></button></div>}
      {success && <div className="bg-emerald-900/30 border border-emerald-800 rounded-xl p-4 text-emerald-400 flex items-center gap-3"><CheckCircle2 size={18} className="shrink-0" /><span>{success}</span><button onClick={dismissMsg} className="ml-auto text-emerald-400 hover:text-emerald-300"><X size={18} /></button></div>}

      {runResult && (
        <div className={`border rounded-xl overflow-hidden ${runResult.result.returncode === 0 ? 'bg-emerald-950/30 border-emerald-800' : 'bg-red-950/30 border-red-800'}`}>
          <div className="px-5 py-3 border-b border-gray-800/60 flex items-center gap-3 flex-wrap">
            {runResult.result.returncode === 0
              ? <CheckCircle2 size={18} className="text-emerald-400 shrink-0" />
              : <AlertCircle size={18} className="text-red-400 shrink-0" />}
            <span className="text-sm font-medium text-white">
              {runResult.result.returncode === 0 ? 'Completed successfully' : `Completed with exit code ${runResult.result.returncode}`}
            </span>
            <span className="text-xs text-gray-500">
              Job #{runResult.index} · ran as {runResult.result.executed_as} · {runResult.result.duration_ms.toFixed(0)}ms
            </span>
            <button onClick={dismissRun} className="ml-auto text-gray-400 hover:text-white transition-colors"><X size={18} /></button>
          </div>
          <div className="px-5 py-3">
            <code className="text-xs bg-gray-950 px-2.5 py-1.5 rounded border border-gray-800 font-mono text-blue-400 block w-fit max-w-full truncate" title={runResult.result.command}>
              {runResult.result.command}
            </code>
          </div>
          <div className="px-5 pb-4 max-h-64 overflow-auto bg-gray-950/60 font-mono text-sm">
            {runResult.result.stdout && (
              <pre className="text-green-400 whitespace-pre-wrap break-words py-2">{runResult.result.stdout}</pre>
            )}
            {runResult.result.stderr && (
              <pre className="text-yellow-400 whitespace-pre-wrap break-words py-2">{runResult.result.stderr}</pre>
            )}
            {!runResult.result.stdout && !runResult.result.stderr && (
              <p className="text-gray-500 py-2">No output</p>
            )}
          </div>
        </div>
      )}

      {jobs.length === 0 ? (
        <div className="bg-gray-900 border border-gray-800 rounded-xl p-12 text-center text-gray-500">
          <Calendar size={48} className="mx-auto mb-4 opacity-20" />
          <p className="text-lg mb-2">No cron jobs configured</p>
          <p className="text-sm">Click "Add Job" to create your first scheduled task.</p>
        </div>
      ) : (
        <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-800 text-gray-400 bg-gray-900/50">
                  <th className="text-left px-5 py-4 font-medium w-12"></th>
                  <th className="text-left px-5 py-4 font-medium min-w-[220px]">Schedule</th>
                  <th className="text-left px-5 py-4 font-medium">Command</th>
                  <th className="text-left px-5 py-4 font-medium hidden lg:table-cell">Comment</th>
                  <th className="text-right px-5 py-4 font-medium">Actions</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => (
                  <tr key={job.index} className={`border-b border-gray-800/50 ${!job.enabled ? 'opacity-50' : 'hover:bg-gray-800/30'}`}>
                    <td className="px-5 py-4">
                      <button onClick={() => handleToggle(job)} disabled={actionLoading || runningIndex !== null}
                        className={`transition-colors ${job.enabled ? 'text-emerald-400 hover:text-emerald-300' : 'text-gray-600 hover:text-gray-500'}`}
                        title={job.enabled ? 'Disable' : 'Enable'}>
                        {job.enabled ? <ToggleRight size={24} /> : <ToggleLeft size={24} />}
                      </button>
                    </td>
                    <td className="px-5 py-4">
                      <div className="flex flex-col gap-2">
                        <span className="font-medium text-gray-200">
                          {formatCron(job.minute, job.hour, job.day, job.month, job.weekday)}
                        </span>
                        <code className="text-xs bg-gray-950 px-2.5 py-1 rounded border border-gray-800 font-mono text-amber-500 w-fit">
                          {job.minute} {job.hour} {job.day} {job.month} {job.weekday}
                        </code>
                      </div>
                    </td>
                    <td className="px-5 py-4">
                      <code className="text-sm bg-gray-950 px-2.5 py-1.5 rounded border border-gray-800 font-mono text-blue-400 truncate block max-w-[250px] xl:max-w-md" title={job.command}>
                        {job.command}
                      </code>
                    </td>
                    <td className="px-5 py-4 text-gray-400 hidden lg:table-cell">{job.comment}</td>
                    <td className="px-5 py-4 text-right">
                      <div className="flex items-center justify-end gap-2">
                        <button onClick={() => handleRun(job)} disabled={actionLoading || runningIndex !== null}
                          className="p-2 text-gray-400 hover:text-emerald-400 hover:bg-emerald-400/10 rounded-lg transition-colors disabled:opacity-50" title="Run now">
                          {runningIndex === job.index ? <Loader2 size={16} className="animate-spin" /> : <Play size={16} />}
                        </button>
                        <button onClick={() => openEdit(job)} disabled={actionLoading || runningIndex !== null}
                          className="p-2 text-gray-400 hover:text-blue-400 hover:bg-gray-800 rounded-lg transition-colors disabled:opacity-50" title="Edit">
                          <Edit2 size={16} />
                        </button>
                        <button onClick={() => handleDelete(job.index)} disabled={actionLoading || runningIndex !== null}
                          className="p-2 text-gray-400 hover:text-red-400 hover:bg-red-400/10 rounded-lg transition-colors disabled:opacity-50" title="Delete">
                          <Trash2 size={16} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {showForm && (
        <div className="fixed inset-0 bg-black/60 backdrop-blur-sm flex items-center justify-center z-50 p-4" onClick={() => setShowForm(false)}>
          <div className="bg-gray-900 border border-gray-800 rounded-xl max-w-lg w-full shadow-2xl overflow-hidden flex flex-col max-h-[90vh]" onClick={(e) => e.stopPropagation()}>
            <div className="p-6 border-b border-gray-800 shrink-0 flex items-center justify-between">
              <h3 className="text-xl font-bold text-white flex items-center gap-2">
                <Calendar className="text-blue-500" size={20} />
                {editingIndex !== null ? 'Edit' : 'Add'} Cron Job
              </h3>
              <button onClick={() => setShowForm(false)} className="text-gray-400 hover:text-white transition-colors">
                <X size={20} />
              </button>
            </div>
            
            <div className="p-6 overflow-y-auto">
              <div className="mb-6">
                <label className="block text-sm text-gray-400 mb-2">Schedule Type</label>
                <div className="grid grid-cols-3 sm:grid-cols-5 gap-2">
                  {(['hourly', 'daily', 'weekly', 'monthly', 'custom'] as PresetType[]).map(p => (
                    <button key={p} type="button" onClick={() => handlePresetChange(p)}
                      className={`px-3 py-2 text-xs font-medium rounded-lg capitalize transition-colors ${preset === p ? 'bg-blue-600 text-white' : 'bg-gray-800 text-gray-400 hover:bg-gray-700 hover:text-gray-200'}`}>
                      {p}
                    </button>
                  ))}
                </div>
              </div>

              <div className="bg-gray-950 border border-gray-800 rounded-lg p-5 mb-6">
                {preset === 'hourly' && (
                  <div>
                    <label className="block text-sm text-gray-400 mb-1.5">Minute of the hour (0-59)</label>
                    <input type="number" min="0" max="59" value={presetTime.split(':')[1] || '0'} onChange={(e) => handleTimeChange(`00:${e.target.value.padStart(2, '0')}`)}
                      className="w-full px-3 py-2.5 bg-gray-900 border border-gray-800 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
                  </div>
                )}
                {preset === 'daily' && (
                  <div>
                    <label className="block text-sm text-gray-400 mb-1.5">Time of day</label>
                    <input type="time" value={presetTime} onChange={(e) => handleTimeChange(e.target.value)}
                      className="w-full px-3 py-2.5 bg-gray-900 border border-gray-800 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 [color-scheme:dark]" />
                  </div>
                )}
                {preset === 'weekly' && (
                  <div className="grid grid-cols-2 gap-4">
                    <div>
                      <label className="block text-sm text-gray-400 mb-1.5">Day of week</label>
                      <select value={presetWeekday} onChange={(e) => handleWeekdayChange(e.target.value)}
                        className="w-full px-3 py-2.5 bg-gray-900 border border-gray-800 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500">
                        <option value="0">Sunday</option>
                        <option value="1">Monday</option>
                        <option value="2">Tuesday</option>
                        <option value="3">Wednesday</option>
                        <option value="4">Thursday</option>
                        <option value="5">Friday</option>
                        <option value="6">Saturday</option>
                      </select>
                    </div>
                    <div>
                      <label className="block text-sm text-gray-400 mb-1.5">Time of day</label>
                      <input type="time" value={presetTime} onChange={(e) => handleTimeChange(e.target.value)}
                        className="w-full px-3 py-2.5 bg-gray-900 border border-gray-800 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 [color-scheme:dark]" />
                    </div>
                  </div>
                )}
                {preset === 'monthly' && (
                  <div className="grid grid-cols-2 gap-4">
                    <div>
                      <label className="block text-sm text-gray-400 mb-1.5">Day of month (1-31)</label>
                      <input type="number" min="1" max="31" value={presetDay} onChange={(e) => handleDayChange(e.target.value)}
                        className="w-full px-3 py-2.5 bg-gray-900 border border-gray-800 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500" />
                    </div>
                    <div>
                      <label className="block text-sm text-gray-400 mb-1.5">Time of day</label>
                      <input type="time" value={presetTime} onChange={(e) => handleTimeChange(e.target.value)}
                        className="w-full px-3 py-2.5 bg-gray-900 border border-gray-800 rounded-lg text-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 [color-scheme:dark]" />
                    </div>
                  </div>
                )}
                {preset === 'custom' && (
                  <div className="grid grid-cols-5 gap-2">
                    {(['minute', 'hour', 'day', 'month', 'weekday'] as const).map((field) => (
                      <div key={field}>
                        <label className="block text-xs text-gray-400 mb-1.5 capitalize">{field}</label>
                        <input type="text" value={form[field]} onChange={(e) => setForm({ ...form, [field]: e.target.value })}
                          className="w-full px-2 py-2.5 bg-gray-900 border border-gray-800 rounded-lg text-white text-sm font-mono focus:outline-none focus:ring-2 focus:ring-blue-500 text-center" />
                      </div>
                    ))}
                  </div>
                )}
                
                <div className="mt-5 pt-4 border-t border-gray-800/60">
                  <p className="text-xs font-medium text-blue-400 mb-1 uppercase tracking-wider">Translates To</p>
                  <p className="text-sm font-medium text-white">{formatCron(form.minute, form.hour, form.day, form.month, form.weekday)}</p>
                </div>
              </div>

              <div className="mb-4">
                <label className="block text-sm text-gray-400 mb-1.5">Command</label>
                <input type="text" value={form.command} onChange={(e) => setForm({ ...form, command: e.target.value })}
                  placeholder="/usr/local/bin/backup.sh"
                  className="w-full px-3 py-2.5 bg-gray-950 border border-gray-800 rounded-lg text-white text-sm font-mono placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-blue-500" />
              </div>
              <div className="mb-2">
                <label className="block text-sm text-gray-400 mb-1.5">Comment (optional)</label>
                <input type="text" value={form.comment} onChange={(e) => setForm({ ...form, comment: e.target.value })}
                  placeholder="Daily backup script"
                  className="w-full px-3 py-2.5 bg-gray-950 border border-gray-800 rounded-lg text-white text-sm placeholder-gray-600 focus:outline-none focus:ring-2 focus:ring-blue-500" />
              </div>
            </div>

            <div className="p-6 border-t border-gray-800 bg-gray-900/80 flex gap-3 justify-end shrink-0">
              <button onClick={() => setShowForm(false)} className="px-5 py-2 text-sm text-gray-400 hover:text-white transition-colors">Cancel</button>
              <button onClick={handleSubmit} disabled={actionLoading || !form.command.trim()}
                className="px-6 py-2 text-sm bg-blue-600 hover:bg-blue-500 text-white font-medium rounded-lg transition-colors flex items-center gap-2 disabled:opacity-50">
                {actionLoading ? <Loader2 size={16} className="animate-spin" /> : (editingIndex !== null ? <Edit2 size={16} /> : <Plus size={16} />)}
                {editingIndex !== null ? 'Save Changes' : 'Create Job'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
