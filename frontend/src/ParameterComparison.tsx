import { useState } from 'react'
import { points, title, type ParameterScore, type ParameterScores } from './api'
import { Blank, Filter, Picker } from './shared'

function display(value: number | null, max: number | null) {
  return value == null ? '—' : points(value, 2) + '/' + max
}

function improved(row: ParameterScore) {
  return row.initial_score != null && row.actual_score != null && row.actual_score > row.initial_score
}

export function ParameterComparison({ scores }: { scores: ParameterScores }) {
  const [query, setQuery] = useState('')
  const [group, setGroup] = useState('all')
  const [filter, setFilter] = useState('all')
  const groups = [
    ['Response', scores.response_parameters],
    ['Service SOP', scores.core_parameters],
    ['Diagnostics', scores.extended_parameters],
  ] as const
  const rows = groups.flatMap(([label, items]) =>
    Object.entries(items).map(([id, row]) => ({ id, label, row })),
  )
  const gaps = rows.filter(({ row }) => !!row.gap).length
  const gains = rows.filter(({ row }) => improved(row)).length
  const visible = rows.filter(({ id, label, row }) =>
    (group === 'all' || label === group) &&
    (filter === 'all' || (filter === 'gaps' && !!row.gap) ||
      (filter === 'improved' && improved(row)) || (filter === 'pending' && row.status === 'pending')) &&
    [id, row.name, row.reason, row.initial_reason, ...Object.keys(row.chapter_gaps || {})]
      .join(' ').toLowerCase().includes(query.trim().toLowerCase()),
  )
  return (
    <>
      <div className="filters">
        <Filter value={query} set={setQuery} placeholder="Find a parameter or chapter" />
        <Picker label="Parameter group" value={group} onChange={setGroup}
          options={[['all', 'All parameters'], ['Response', 'Response'], ['Service SOP', 'Service SOP'], ['Diagnostics', 'Diagnostics']]} />
        <Picker label="Score comparison" value={filter} onChange={setFilter}
          options={[['all', 'All results'], ['gaps', 'Below target'], ['improved', 'Improved'], ['pending', 'Pending review']]} />
      </div>
      <p className="hint px-5 pb-4" aria-live="polite">
        Showing {visible.length} of {rows.length} · {gains} improved · {gaps} below target.
        {' '}Before shows the first measured score when a check was repeated.
        {' '}Service and diagnostic scores average applicable chapters.
      </p>
      {visible.length === 0 ? <Blank>No parameters match these filters.</Blank> : (
        <div className="table-scroll tall">
          <table aria-label="Parameter scores before and after repair">
            <thead>
              <tr>
                <th>Parameter</th><th>Expected</th><th>Before</th><th>Actual</th>
                <th>Gap</th><th>Explanation and action</th>
              </tr>
            </thead>
            <tbody>
              {visible.map(({ id, label, row }) => (
                <tr key={id}>
                  <td className="min-w-44">
                    <b>{id} · {row.name}</b>
                    <small>{label} · {title(row.status)}</small>
                  </td>
                  <td>{display(row.expected_score, row.max_score)}</td>
                  <td>{display(row.initial_score, row.max_score)}</td>
                  <td className={improved(row) ? 'font-semibold text-teal-700' : 'font-semibold'}>
                    {display(row.actual_score, row.max_score)}
                  </td>
                  <td className={row.gap ? 'font-semibold text-amber-800' : ''}>{row.gap ?? '—'}</td>
                  <td className="min-w-64">
                    {row.initial_reason && <p className="mb-1">Before · {row.initial_reason}</p>}
                    {row.reason}
                    {row.corrective_action && <p className="mt-1 font-medium">{row.corrective_action}</p>}
                    {!!Object.keys(row.chapter_gaps || {}).length && (
                      <p className="mt-1 text-amber-800">Below target · {Object.keys(row.chapter_gaps || {}).join(', ')}</p>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
