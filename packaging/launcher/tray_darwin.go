package main

// Native menu-bar and LaunchAgents support follow macOS release approval.
func startTray(_ string, _ *trayModel, _ *launcherLog) func() { return func() {} }

func startupSetting(_, _ string) autostartSetting {
	return autostartSetting{enabled: func() bool { return false }}
}
