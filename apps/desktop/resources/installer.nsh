!define STUDIO_OPEN "Software\Classes\Applications\studio-mtng.exe"

!macro StudioMedia action ext
  !if "${action}" == "add"
    WriteRegStr HKCU "${STUDIO_OPEN}\SupportedTypes" ".${ext}" ""
    WriteRegStr HKCU "Software\Classes\SystemFileAssociations\.${ext}\shell\studio-mtng.transcribe" "" "Transcribe with studio-mtng"
    WriteRegStr HKCU "Software\Classes\SystemFileAssociations\.${ext}\shell\studio-mtng.transcribe" "Icon" "$INSTDIR\studio-mtng.exe"
    WriteRegStr HKCU "Software\Classes\SystemFileAssociations\.${ext}\shell\studio-mtng.transcribe" "MultiSelectModel" "Single"
    WriteRegStr HKCU "Software\Classes\SystemFileAssociations\.${ext}\shell\studio-mtng.transcribe\command" "" '"$INSTDIR\studio-mtng.exe" --transcribe "%1"'
  !else
    DeleteRegKey HKCU "Software\Classes\SystemFileAssociations\.${ext}\shell\studio-mtng.transcribe"
  !endif
!macroend

!macro StudioMediaTypes action
  !insertmacro StudioMedia '${action}' mp4
  !insertmacro StudioMedia '${action}' mkv
  !insertmacro StudioMedia '${action}' webm
  !insertmacro StudioMedia '${action}' mp3
  !insertmacro StudioMedia '${action}' wav
  !insertmacro StudioMedia '${action}' vav
  !insertmacro StudioMedia '${action}' m4a
  !insertmacro StudioMedia '${action}' mov
  !insertmacro StudioMedia '${action}' flac
  !insertmacro StudioMedia '${action}' aac
  !insertmacro StudioMedia '${action}' ogg
!macroend

!macro StudioUserPath action
  System::Call 'Kernel32::SetEnvironmentVariableW(w "STUDIO_MTNG_INSTALL_DIR", w "$INSTDIR")'
  nsExec::ExecToLog '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command "$$ErrorActionPreference = $\'Stop$\'; $$dir = $$env:STUDIO_MTNG_INSTALL_DIR; $$key = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey($\'Environment$\'); $$value = $$key.GetValue($\'Path$\', $\'$\', $\'DoNotExpandEnvironmentNames$\'); $$kind = if ($$key.GetValueNames() -contains $\'Path$\') { $$key.GetValueKind($\'Path$\') } else { $\'ExpandString$\' }; $$parts = @(if ($$value) { $$value -split $\';$\' }); $$parts = @($$parts | Where-Object { $$_.Trim().TrimEnd([char]92) -ne $$dir.TrimEnd([char]92) }); if ($\'${action}$\' -eq $\'add$\') { $$parts += $$dir }; $$key.SetValue($\'Path$\', ($$parts -join $\';$\'), $$kind)"'
  Pop $0
  ${If} $0 != 0
    DetailPrint "Could not update the studio-mtng entry in user PATH."
  ${EndIf}
  System::Call 'User32::SendMessageTimeoutW(p 0xFFFF, i 0x001A, p 0, w "Environment", i 2, i 1000, *p .r0)'
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
!macroend

!macro customInstall
  WriteRegStr HKCU "${STUDIO_OPEN}" "FriendlyAppName" "studio-mtng"
  WriteRegStr HKCU "${STUDIO_OPEN}\shell\open\command" "" '"$INSTDIR\studio-mtng.exe" --transcribe "%1"'
  !insertmacro StudioMediaTypes add
  !insertmacro StudioUserPath add
!macroend

!macro customUnInstall
  DeleteRegKey HKCU "${STUDIO_OPEN}"
  !insertmacro StudioMediaTypes remove
  !insertmacro StudioUserPath remove
!macroend
