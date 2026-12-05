import { expect, test } from 'bun:test'
import { dictationAccelerator } from './dictationShortcut'

test('equivalent Windows shortcuts share a registration and hold mode accepts one function key', () => {
  expect(dictationAccelerator('Ctrl + Alt + space', false, 'win32')).toBe('Alt+CommandOrControl+Space')
  expect(dictationAccelerator('Alt+CommandOrControl+Space', false, 'win32')).toBe('Alt+CommandOrControl+Space')
  expect(dictationAccelerator('Ctrl+CommandOrControl+F9', false, 'win32')).toBeUndefined()
  expect(dictationAccelerator('Ctrl+F9', true, 'win32')).toBeUndefined()
  expect(dictationAccelerator('f9', true, 'win32')).toBe('F9')
})
