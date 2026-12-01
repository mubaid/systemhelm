const months = [
  '', 'January', 'February', 'March', 'April', 'May', 'June', 
  'July', 'August', 'September', 'October', 'November', 'December'
]

const daysOfWeek = [
  'Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'
]

export function formatCron(minute: string, hour: string, day: string, month: string, weekday: string): string {
  try {
    const isEvery = (val: string) => val === '*'
    const isNum = (val: string) => /^\d+$/.test(val)
    const pad = (val: string) => val.padStart(2, '0')

    // Every minute
    if (isEvery(minute) && isEvery(hour) && isEvery(day) && isEvery(month) && isEvery(weekday)) {
      return 'Every minute'
    }
    
    // Every X minutes
    if (minute.startsWith('*/') && isNum(minute.slice(2)) && isEvery(hour) && isEvery(day) && isEvery(month) && isEvery(weekday)) {
      return `Every ${minute.slice(2)} minutes`
    }

    // Hourly
    if (isNum(minute) && isEvery(hour) && isEvery(day) && isEvery(month) && isEvery(weekday)) {
      if (minute === '0') return 'Every hour, on the hour'
      return `Hourly at minute ${minute}`
    }

    // Daily
    if (isNum(minute) && isNum(hour) && isEvery(day) && isEvery(month) && isEvery(weekday)) {
      return `Every day at ${pad(hour)}:${pad(minute)}`
    }

    // Weekly
    if (isNum(minute) && isNum(hour) && isEvery(day) && isEvery(month) && isNum(weekday)) {
      const dayName = daysOfWeek[parseInt(weekday, 10) % 7]
      return `Every ${dayName} at ${pad(hour)}:${pad(minute)}`
    }

    // Monthly
    if (isNum(minute) && isNum(hour) && isNum(day) && isEvery(month) && isEvery(weekday)) {
      return `On day ${day} of every month at ${pad(hour)}:${pad(minute)}`
    }
    
    // Yearly
    if (isNum(minute) && isNum(hour) && isNum(day) && isNum(month) && isEvery(weekday)) {
      const monthName = months[parseInt(month, 10)]
      return `On ${monthName} ${day} at ${pad(hour)}:${pad(minute)}`
    }

    // Custom combinations
    const desc = []
    
    if (isNum(hour) && isNum(minute)) {
      desc.push(`At ${pad(hour)}:${pad(minute)}`)
    } else {
      if (!isEvery(minute)) {
        if (minute.startsWith('*/')) desc.push(`every ${minute.slice(2)} minutes`)
        else desc.push(`minute ${minute}`)
      }
      if (!isEvery(hour)) {
        if (hour.startsWith('*/')) desc.push(`every ${hour.slice(2)} hours`)
        else desc.push(`hour ${hour}`)
      }
    }
    
    if (!isEvery(day)) {
      if (day.startsWith('*/')) desc.push(`every ${day.slice(2)} days`)
      else desc.push(`day ${day}`)
    }
    if (!isEvery(month)) {
      if (isNum(month)) desc.push(`in ${months[parseInt(month, 10)]}`)
      else desc.push(`month ${month}`)
    }
    if (!isEvery(weekday)) {
      if (isNum(weekday)) desc.push(`on ${daysOfWeek[parseInt(weekday, 10) % 7]}`)
      else if (weekday.includes('-')) {
        const parts = weekday.split('-')
        if (parts.length === 2 && isNum(parts[0]) && isNum(parts[1])) {
          desc.push(`on ${daysOfWeek[parseInt(parts[0], 10) % 7]} through ${daysOfWeek[parseInt(parts[1], 10) % 7]}`)
        } else {
          desc.push(`weekday ${weekday}`)
        }
      } else {
        desc.push(`weekday ${weekday}`)
      }
    }
    
    if (desc.length === 0) return 'Custom schedule'
    return desc.join(', ').replace(/^[a-z]/, match => match.toUpperCase())

  } catch {
    return 'Custom schedule'
  }
}
