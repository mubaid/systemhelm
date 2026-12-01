import { describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { FileViewerModal, detectViewerKind } from './FileViewerModal'
import { MarkdownRenderer } from '../lib/markdown'
import type { FileInfo } from '../types/api'

vi.mock('../lib/api', () => ({
  getFileContent: vi.fn(),
  downloadFile: (p: string) => `/api/files/download?path=${encodeURIComponent(p)}`,
  previewFile: (p: string) => `/api/files/preview?path=${encodeURIComponent(p)}`,
}))

import { getFileContent } from '../lib/api'

function makeFile(name: string, size = 1234): FileInfo {
  return {
    name,
    path: `/tmp/${name}`,
    is_dir: false,
    is_file: true,
    is_link: false,
    size,
    permissions: 'rw-r--r--',
    octal: '644',
    owner: 'root',
    group: 'root',
    modified: 1700000000,
    mime_type: '',
  }
}

describe('detectViewerKind', () => {
  it('classifies common file extensions accurately', () => {
    expect(detectViewerKind('README.md')).toBe('markdown')
    expect(detectViewerKind('photo.png')).toBe('image')
    expect(detectViewerKind('clip.mp4')).toBe('video')
    expect(detectViewerKind('song.mp3')).toBe('audio')
    expect(detectViewerKind('manual.pdf')).toBe('pdf')
    expect(detectViewerKind('config.json')).toBe('json')
    expect(detectViewerKind('data.csv')).toBe('csv')
    expect(detectViewerKind('script.py')).toBe('text')
    expect(detectViewerKind('archive.zip')).toBe('binary')
  })
})

describe('MarkdownRenderer', () => {
  it('renders headings, tables, code blocks, and strips unsafe javascript links', () => {
    const md = [
      '# Hello Title',
      '',
      'Click [safe](https://example.com) and [evil](javascript:alert(1)).',
      '',
      '| Name | Value |',
      '| --- | --- |',
      '| foo | 42 |',
    ].join('\n')

    const { container } = render(<MarkdownRenderer content={md} />)
    expect(screen.getByRole('heading', { level: 1, name: 'Hello Title' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'safe' })).toHaveAttribute('href', 'https://example.com')
    expect(screen.queryByRole('link', { name: 'evil' })).not.toBeInTheDocument()
    expect(container.querySelector('table')).toBeTruthy()
    expect(screen.getByText('foo')).toBeInTheDocument()
    expect(screen.getByText('42')).toBeInTheDocument()
  })
})

describe('FileViewerModal', () => {
  it('renders Markdown preview by default and allows switching to Raw or Edit', async () => {
    const mockedGet = vi.mocked(getFileContent)
    mockedGet.mockResolvedValueOnce({
      path: '/tmp/notes.md',
      content: '# My Notes\n\nSome **bold** text.',
      encoding: 'utf-8',
      is_binary: false,
    })

    const onEdit = vi.fn()
    render(<FileViewerModal file={makeFile('notes.md')} onClose={() => {}} onEdit={onEdit} />)

    await waitFor(() => {
      expect(screen.getByRole('heading', { level: 1, name: 'My Notes' })).toBeInTheDocument()
    })

    fireEvent.click(screen.getByRole('button', { name: /Raw/i }))
    expect(screen.getByText('# My Notes')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Edit/i }))
    expect(onEdit).toHaveBeenCalledTimes(1)
  })

  it('renders image, video, audio, and pdf previews via /api/files/preview', () => {
    const { rerender, container } = render(
      <FileViewerModal file={makeFile('pic.png')} onClose={() => {}} onEdit={() => {}} />,
    )
    const img = screen.getByRole('img', { name: 'pic.png' })
    expect(img).toHaveAttribute('src', '/api/files/preview?path=%2Ftmp%2Fpic.png')

    rerender(<FileViewerModal file={makeFile('movie.mp4')} onClose={() => {}} onEdit={() => {}} />)
    expect(container.querySelector('video')?.getAttribute('src')).toBe('/api/files/preview?path=%2Ftmp%2Fmovie.mp4')

    rerender(<FileViewerModal file={makeFile('track.mp3')} onClose={() => {}} onEdit={() => {}} />)
    expect(container.querySelector('audio')?.getAttribute('src')).toBe('/api/files/preview?path=%2Ftmp%2Ftrack.mp3')

    rerender(<FileViewerModal file={makeFile('guide.pdf')} onClose={() => {}} onEdit={() => {}} />)
    expect(container.querySelector('iframe')?.getAttribute('src')).toBe('/api/files/preview?path=%2Ftmp%2Fguide.pdf')
  })
})
