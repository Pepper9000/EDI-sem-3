import React, { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { ModalDialog } from './ModalDialog'

function DialogHarness({ canClose = true }) {
  const [open, setOpen] = useState(false)
  return (
    <div>
      <button type="button" onClick={() => setOpen(true)}>
        Open Dialog
      </button>
      <button type="button">Outside Button</button>
      <ModalDialog isOpen={open} onClose={() => setOpen(false)} labelledBy="test-dialog-title" canClose={canClose}>
        <h2 id="test-dialog-title">Test Modal</h2>
        <button type="button" onClick={() => setOpen(false)}>First Action</button>
        <input aria-label="Dialog Input" />
        <button type="button" onClick={() => setOpen(false)}>Last Action</button>
      </ModalDialog>
    </div>
  )
}

describe('ModalDialog', () => {
  it('moves focus inside dialog on open, traps Tab/Shift+Tab, closes on Escape, and restores focus', async () => {
    const user = userEvent.setup()
    render(<DialogHarness />)

    const trigger = screen.getByRole('button', { name: 'Open Dialog' })
    await user.click(trigger)

    const dialog = screen.getByRole('dialog', { name: 'Test Modal' })
    expect(dialog).toHaveAttribute('aria-modal', 'true')

    const firstAction = screen.getByRole('button', { name: 'First Action' })
    const input = screen.getByLabelText('Dialog Input')
    const lastAction = screen.getByRole('button', { name: 'Last Action' })
    expect(firstAction).toHaveFocus()

    await user.tab()
    expect(input).toHaveFocus()
    await user.tab()
    expect(lastAction).toHaveFocus()

    // Forward Tab from last element wraps back to first inside dialog
    await user.tab()
    expect(firstAction).toHaveFocus()

    // Backward Shift+Tab from first element wraps to last inside dialog
    await user.tab({ shift: true })
    expect(lastAction).toHaveFocus()

    // Escape closes and restores focus to trigger
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(trigger).toHaveFocus()
  })

  it('closes on overlay backdrop click when closable and blocks closing when canClose is false', async () => {
    const user = userEvent.setup()
    const { rerender } = render(<DialogHarness canClose={true} />)

    await user.click(screen.getByRole('button', { name: 'Open Dialog' }))
    const overlay = screen.getByRole('dialog', { name: 'Test Modal' })
    await user.click(overlay)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    rerender(<DialogHarness canClose={false} />)
    await user.click(screen.getByRole('button', { name: 'Open Dialog' }))
    await user.keyboard('{Escape}')
    expect(screen.getByRole('dialog', { name: 'Test Modal' })).toBeInTheDocument()
  })
})
