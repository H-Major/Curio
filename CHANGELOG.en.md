# Curio release notes

## [Unreleased]

## [0.5.15] - 2027-01-02

Stop Curio and back up your instance before upgrading. Upgrading from v0.5.14 requires no database migration or relay upgrade. For earlier versions, follow the upgrade notes below.

### Changed

- Updated the website copy and first-use demo, including the desktop framing. The download section now identifies Intel Macs as unsupported and uses consistent labels for both Windows architectures.

### Fixed

- On Windows, update checks and downloads read the current proxy settings for each request, including the current user's manual system proxy. When the proxy connection or transfer fails, the updater tries a direct connection and resumes from the saved download progress.

## [0.5.14] - 2027-01-02

Stop Curio and back up your instance before upgrading. Back up and upgrade self-hosted relays first to enable QR sign-in and the new download list. Upgrading from v0.5.13 requires no new database migration. If you are running an earlier version, follow the v0.5.13 upgrade notes below.

### Added

- Open the phone and browser connection option in the desktop computer picker. Scan an automatically refreshed QR code to open the local workspace without typing a password. Browser sign-in keeps you signed in by default.
- Windows and Linux support ARM64 packages and updates for the installed architecture. There are 11 packages across three platforms. Linux and macOS users can copy a one-line desktop install command from the website.

### Changed

- The computer picker shows the OS, connection type, and latency in separate columns. The desktop app saves sidebar width locally and preserves the layout when switching computers.
- Local dictation sends PCM audio directly. Refined API key and unknown-model icons, the right sidebar transition, and Windows caption button hover styling.

## [0.5.13] - 2027-01-02

Stop Curio and back up your instance. **Upgrade the relay first, then update every computer. Older clients cannot relay traffic through the new server.** Before upgrading a self-hosted relay, stop it and back up its configuration and full data directory. The first start migrates the database to r0007, preserves monthly usage and starts daily accounting. To roll back, restore the previous binary and its matching backup together.

### Added

- Computers can connect directly over the internet and switch between P2P and relay paths as network conditions change. The computer picker and admin console show the active path. Browser access through the web portal still uses the relay.
- Relay operators can set standard bandwidth, daily and monthly traffic limits and overage bandwidth per plan, and create a custom invitation code.

### Fixed

- Installation and restart can proceed during a background update check. Progress stays in sync across windows.
- Aligned the desktop settings header with the chat panel and kept the thinking icon in place. Adjusted the website download order and demos.
- Development reloads now rebuild the remote agent when needed to keep it up to date.

## [0.5.12] - 2027-01-02

Stop Curio and back up your instance before upgrading. Update self-hosted relays to refresh the embedded workspace. No database migration is required.

### Changed

- Settings → API Key now shows the provider, masked key and enabled harnesses in three columns. Hover over a harness icon to see its name or click for details.
- The Curio wordmark, computer icon and arrow in the desktop sidebar now form one button. Click anywhere on it to open the computer picker.

### Fixed

- Added missing light and dark icons across all 56 provider presets in onboarding and settings. Provider and model icons now use the same display size.

## [0.5.11] - 2027-01-02

Stop Curio and back up your instance before upgrading. Update self-hosted relays to refresh the embedded workspace. No database migration is required.

### Added

- Select Custom service in the provider list under Settings → API Key. Enter a public HTTPS URL, protocol and key to load the model list. If discovery fails, enter a model ID manually.

### Changed

- Raised the cumulative GIF preview limit to one billion pixels across all frames. Existing attachments keep their preview status.
- Side chats follow the main conversation’s font size and line height. Characters in the thinking indicator bounce in sequence.
- The website now shows first-time setup and session import, updates the cross-device collaboration and remote tools demos, and fixes an obscured device picker on phones.

### Fixed

- Remote workspaces restore subscriptions and catch up on missed answers after reconnecting or returning to the foreground. Visible tasks with prolonged gaps in updates are checked automatically. Drafts are preserved and questions are never resubmitted during recovery.

## [0.5.10] - 2027-01-02

Stop Curio and back up your instance before upgrading. The official relay has moved to [link.curio.net.cn](https://link.curio.net.cn/connect). The previous endpoint is retired. Saved addresses stay unchanged. If you used the previous address, sign out of the relay, restore the default URL under Server options and sign back in. Update self-hosted relays for the embedded workspace.

### Added

- Preview animated GIFs in new uploads, files delivered in answers and execution details.

### Changed

- Remote access hides the server URL by default. Sign in or register directly, or expand Server options to change the URL, enter a certificate fingerprint or test the connection.
- Composer option lists fit their content. Improved narrow layouts, the mobile model button and the reasoning effort slider.

- The website shows provider icons in four rows on wide screens and seven per row on phones. Model and provider descriptions appear on separate lines.
- Reduced the macOS title bar height from 40 px to 36 px to match the Windows default.

### Fixed

- Fixed scroll following when switching execution previews or starting a new turn. Branch previews and run details now show the same committed answer text.
- Fixed excess whitespace in the mobile website demo and white flashes while demos load.
- The macOS title bar matches the sidebar color again. You can drag an empty area of the title bar to move the window or double-click it to zoom or restore the window.
- Fixed the gray top edge and button background on Windows and prevented the window from growing taller after restoring it.

## [0.5.9] - 2027-01-02

Stop Curio and back up your instance before upgrading. Update self-hosted relays for the embedded workspace. New Windows installations start silently at sign-in by default.

### Added

- Preselect sessions by directory and import them with a project during setup or from Settings.
- Install and enable voice input in the background during setup. Uploads and files delivered in answers now support any format, including files without extensions.

### Changed

- Desktop device tabs share a row with window controls. Closing the last panel tab collapses the right sidebar. The website demo uses real workspace components, and the Windows installer has a new preview.
- Reference sessions from the composer’s + menu on all devices. Improved mobile menu sizing, paths, recording waveforms, reasoning effort ticks and installation progress bars.

### Fixed

- Returning to an active response no longer scrolls from the top. Selecting a device tab from Settings returns to the workspace and retains focus.

## [0.5.8] - 2027-01-02

Stop Curio and back up your instance before upgrading. The personal database migrates to 0026 automatically. To roll back, restore both the previous application and the backup. Update self-hosted relays for the new embedded workspace.

### Added

- Type `@` to find files, folders and conversations. Move or delete a path as a unit and undo edits. Drafts, queued questions and re-edited messages retain path markers.
- Drag projects to reorder them. Creating, renaming and importing projects now allows duplicate names.
- Side chats use the main composer and support voice input.

### Improvements and fixes

- Restored automatic image display, including images generated in the current answer. Execution status and details follow the body font size.
- Side-by-side view appears only for conversations with a parent. The right sidebar starts collapsed without a saved preference. Only running conversations show a spinner.
- Desktop deletion and archiving prompts appear near the click. Simplified comments on selected text and aligned switches, icons and reasoning controls.

## [0.5.7] - 2027-01-02

Stop Curio and back up your instance before upgrading. The personal database migrates to 0024 automatically. For self-hosted relays, stop the service and back up the binary, configuration and entire data directory before upgrading the relay and clients together. The relay database migrates to r0006. Restore both the previous binary and its backup to roll back. Sites older than r0003 should review the [legacy account migration notes](https://github.com/H-Major/Curio/blob/v0.5.7/app/remote/deploy/README.md) first to avoid losing anonymous account data.

### Added

- Open a side chat in the right sidebar or type `/btw`. Ask follow-up questions while the main answer is streaming and switch harnesses independently. Closing a side chat deletes its history.
- Import local projects in batches by source during setup or in Settings. From a project menu, preview and select local conversations from all four harnesses or select the most recent ones by count.
- Manage local and saved API keys in one place and configure connections per harness. Add multiple Codex subscriptions, choose an account per conversation and check its quota.
- On desktop, add selected text to a chat and double-click sidebar titles to rename them. Edit unfinished questions in place and keep the original draft for each answer version.

### Changed

- Configure an API key and install a harness on demand during setup. Choose an available model to enter the workspace. Messages sent during generation now guide the current answer by default or queue when guidance is unavailable. Turn this off in input settings.
- Select file references per turn. When an answer finishes successfully in the background with no viewers on any device, the conversation and project move up and retain their positions after reading. Project connection lights appear only in All Devices.
- Relay administrators can manage registration and plans separately. Assign a plan to code-free signups. An invitation code takes priority when supplied. Failed remote connections can now prompt a version check and client update.

### Fixed

- Improved scrolling during streaming, mobile keyboard transitions and narrow desktop layouts. Desktop windows bundle offline fonts and sidebar projects expand and collapse smoothly.
- Read project history under the development account and skip unfinished OpenCode answers. Restored compatibility with retries of legacy code-free registrations after upgrades from r0003 or r0004.

## [0.5.6] - 2027-01-01

Stop Curio and back up your instance before upgrading. Update self-hosted relays as well so the public portal serves the workspace interface from this release.

### Added

- The right sidebar supports tool tabs. Open multiple file and terminal tabs, with one tab each for Git and library materials. The same device restores tabs and viewing positions when you return to a conversation or reopen the workspace.
- Attach original MP4 and MOV files to chat messages and follow-up guidance. Each file can be up to 100 MiB, and the selected harness handles the attachment.
- Install the latest official harness from its settings page. Curio now detects Antigravity Desktop on Windows, macOS, and Linux.

### Changed

- Unified execution status, details, and elapsed time across a conversation turn. Sidebar projects, chats, and device tabs reflect activity and unread status. All Devices uses a stacked-display icon, and project rows use a subtler device name color.
- The device you are operating installs the speech model and transcribes audio locally. Other computers receive the transcribed text. Recording is unavailable in the public portal and on mobile web.
- On phones, Enter inserts a new line and the Send button submits the message. The composer plus menu aligns with the input box.

### Fixed

- Improved phone layout as the keyboard opens and closes, keeping the end of the conversation visible.
- Detect DeepSeek Harness installed via NVM. Managed installs and connections now accept differences in the program’s reported version format.

## [0.5.5] - 2027-01-01

Stop Curio and back up your instance before upgrading. The personal database migrates automatically to `0023` to store sidebar to-do flags. The backend adds `ruopus==0.2.0` for Opus speech decoding; source installs should sync dependencies using the setup script.

### Added

- Added to-do flag markers for chat conversations in the sidebar, toggled from the conversation menu.
- Adjacent tool steps can now collapse in place, showing the current action and group elapsed time.
- Moved the reference-chat entry into the composer plus menu on narrow screens.

### Changed

- Voice input now compresses segments and overlaps upload with transcription, logging timing for each stage.
- Moved Add File to the end of the composer plus menu. Moved execution step arrows after the name and toned down failure hints.
- Hidden the encrypted relay label in the mobile device list and the local connection indicator; status summaries only count hidden conversations, and inactive device chat titles display model icons.

### Fixed

- Restored reading position when switching back to a chat based on bottom lock or visible paragraph. Fixed auto-scroll interruptions when sending as the keyboard closes, and enlarged the scroll-to-bottom button while generating.
- Prevented the mobile keyboard from opening automatically when opening, selecting, or closing referenced chats. Adapted mobile composer menu sizing.
- Shown the new-chat button only on expanded project rows on mobile. Tapping the active conversation in the mobile sidebar now returns to the conversation view.
- Fixed the bottom gray bar in the workspace and drawers on iPhone remote browsers, lowered the mobile undo toast, and tightened styles across viewports.

## [0.5.4] - 2027-01-01

Stop Curio and back up your instance before upgrading. The personal database migrates automatically and preserves existing chats. Upgrade the client, backend and any self-hosted relay together to use the new execution timeline protocol.

### Changed

- Instance owners can use native Harness tools in regular chats. A new chat gets its own working directory when no directory is selected.
- Tool steps, permission requests and progress images appear in order within the answer. Independent background tasks can be viewed and stopped individually in the right sidebar.
- The desktop and mobile website demos now show switching from Codex to OpenCode. The mobile landing page also has an updated opening layout and section divider.

### Removed

- Removed the retired desktop IDE integration. Existing chats are still readable. Select an available model to continue a chat.

### Fixed

- Curio now reopens its desktop window on Windows and macOS after installing an update and confirming that the new service is ready.
- Cross-chat messaging now blocks duplicate sends within a turn and replay of an already accepted message when an incoming message starts a new turn.
- Fixed missing source context and history summaries in the first message of a new branch. Long-history summarization and in-turn compaction respect the input budget.
- Fixed progress image thumbnails failing to recover after reconnecting and execution records going missing during long turns.
- Corrected workspace and drawer height when Curio is opened from the iOS Home Screen, while preserving the top safe area.

## [0.5.3] - 2026-12-31

Stop Curio and back up your instance before upgrading. If you host a relay, stop it, back it up and upgrade it separately to update the embedded portal.

### Added

- Desktop now has a separate, enabled-by-default setting for automatic update installation. When the workspace is idle and the update is ready, a 15-second countdown lets you install immediately or defer.

### Changed

- Switch between independent desktop and mobile demos on the website. The message options demo now shows five Codex models.
- The website adds demos for cross-device collaboration, files and terminal commands, plus a supported model list and guidance for connecting with an API key. The layout also adapts to smaller screens.
- Chat references and cross-device messages share project-colored labels. Expand a message to see chat details. The project control and device label now align with the composer edges.
- Selected items in the workspace sidebar use rounded ends with updated icon and text spacing.

### Fixed

- Returning users can start typing in a new chat immediately and send with their saved model while the model list loads or is temporarily unreachable. If submission is rejected, the draft stays available to edit or resend.
- Manual connection checks report success after the model list refreshes. If the refresh fails, users can reload the status.
- Execution details show step counts and elapsed time once execution data is available. The second line appears when there is an action or summary to show.
- Fixed model icon loading on the local development page. The remote connection agent's protocol definition now matches the backend and is checked at development startup and during packaging.

## [0.5.2] - 2026-12-31

Stop Curio and back up your instance before upgrading. If you host a relay, stop it, back it up and upgrade it separately for the new multi-device workspace and registration flow. Create new accounts in the client under Settings → Remote connection. Existing accounts can still sign in on the web.

### Added

- All devices brings together projects and chats from connected computers. Switch computers using desktop tabs or the mobile sidebar. Indicators next to device names show connections, active replies and unread results.

### Changed

- Drag a chat from the sidebar into the conversation to reference it. The drag preview uses the project color. References and incoming and outgoing messages show the corresponding model icon.
- The model list, composer and sidebar share model icons. On desktop and mobile, select the model name to expand the options panel upward. It collapses after selection. Response length is now in the plus menu.
- Collapsed execution details show a two-line summary. The website now demonstrates device switching, cross-device agent collaboration, files and terminal commands.

### Fixed

- The Windows taskbar and tray both show Curio. The branch action stays hidden for text selections that cannot start a branch.
- On macOS, reopening Curio during an update now waits for the updater to finish so a second launch cannot interrupt installation. Staging and backup directories no longer use the `.app` extension to prevent macOS from mistaking them for installed apps.

## [0.5.1] - 2026-12-31

Stop Curio and back up your instance before upgrading. Stop and back up self-hosted relays before updating them separately to enable backoff after failed member sign-ins.

### Changed

- Returning to the bottom scrolls smoothly and continues following streaming replies. Collapsed execution details show the heading and status.
- On phones, the Harness selector is larger, and sidebar and menu heights leave less blank space at the bottom.

### Fixed

- The chat composer and the landing page demo composer remain visible when the mobile keyboard opens.
- Remote replies and execution details sync automatically when the connection recovers. Drafts can still be sent when a background refresh fails. Follow-up messages can use the current path after new messages are appended. If an existing reply is replaced, the view refreshes and retains the draft.
- Follow-up messages after a cancellation retain the partial reply, the original instructions, and attachments.
- Fixed a conversation list error when referencing a standalone chat with no project color on another device.

### Security

- The relay backs off after failed member sign-ins in the browser and installed client, tracking failures by account and source address.

## [0.5.0] - 2026-12-31

Stop Curio and back up the entire instance before upgrading. On first launch, Curio assigns colors to existing projects and upgrades the personal library to store chat references and messages. For cross-device messaging, update all participating computers and your self-hosted relay.

### Added

- Reference one or more chats with **+** or `@` in the composer, or drag them from the sidebar. Filter by device, search by chat name, and use project names and colors to tell similar chats apart. You can review and revoke references.
- The agent in your chat can send messages to referenced chats, and recipients can reply directly. Each chat keeps its own context, files, and tool permissions. The two chats can use different Harnesses and models.
- An incoming message starts a turn in an idle chat. Active chats try to handle it through steering. Each source can start up to three turns in the same destination per rolling 60 seconds. Additional messages wait until the rate drops. Curio notifies the sender of confirmed failures.
- Project folders get colors automatically. Pick a preset, choose a custom color, or shuffle the color in the project menu.

### Changed

- Updated the Curio icon on the web, mobile home screens, desktop packages, and relay sites.

### Fixed

- Fixed a permissions issue with temporary credentials that could prevent DeepSeek Harness from starting a regular chat.

## [0.4.13] - 2026-12-30

Upgrade self-hosted relays separately to enable release notifications. Stop the service and back up your data first.

### Added

- Desktop packages can receive stable release notifications when connected to a relay or reconnecting. Curio verifies the version with GitHub, respects your automatic download preference, and checks every six hours.

### Changed

- On phones, the bottom sidebar buttons sit higher, the overlay extends to the status bar, and the plus and Harness menus are larger. Sidebar group headings are lighter on all devices.
- Scrolling follows the answer smoothly after sending and stays in sync as execution details expand or collapse. Offline and unavailable execution detail notices appear after ten continuous seconds and clear on recovery.

### Fixed

- Follow-up questions on the same branch retain the original instructions and attachments after you cancel an answer.
- Mobile sidebar text no longer covers the New chat button.

## [0.4.12] - 2026-12-30

### Changed

- The mobile sidebar and computer picker show connection status. New chat and Settings stay side by side at the bottom of the sidebar. Sidebar and header text is larger, the plus and Harness menus adapt to screen height, and quota labels are shorter.
- Changing question options immediately saves the project or account defaults. Empty drafts also sync the selected destination.

### Fixed

- A single tap on the top-left menu now opens the mobile sidebar reliably.
- If voice recognition stalls while finishing, Curio exits recognition and keeps any transcript segments it can insert.

## [0.4.11] - 2026-12-30

Each time you sign in manually on an installed client, remote access and incoming connections from devices on the same account are enabled. You can disable incoming connections in Settings. Restarts and automatic session renewals preserve your choice. For self-hosted relays, stop the service and back it up before upgrading the portal and admin console separately from the client.

### Changed

- On phones, switch between computers or disconnect them from the sidebar. When adding a computer, the current workspace stays open until the new one is ready, even if you cancel or the connection fails.
- Relay administrators can view and edit quotas in GB and Mbps. Existing limits stay the same.
- The local tab shows the computer name. The device picker uses consistent OS names and shows only the username for the account. Clicking the local status dot no longer opens a pop-up.
- Fixed the overview layout when the machine tab bar appears or disappears and restored launching the installed app directly from the macOS Dock.

- Open the official website from Settings. The relay account form makes it easier to switch between sign-in and registration or go back. Changing servers during registration refreshes the invite code requirement.
- The launcher opens the workspace directly in the browser. Fixed Windows certificate store detection for WSL system services.
- Development startup now rebuilds the remote connection agent when its source changes.
- The headline, buttons and developer card stay in place when you scroll back to the top of the landing page.
- The relay landing page now shows download and remote access side by side. Sign-in and registration both link back to the homepage, and required invite codes have a red asterisk.
- Fixed a 404 when opening Connect to my computer on the official landing page. Self-hosted relays still use their own sign-in page.
- The landing page opens in English unless you have a saved preference. Switch languages to the left of the GitHub button.
- On Linux and WSL2, the `curio` shortcut opens the running instance from a source installation using its current protocol and mode.

## [0.4.10] - 2026-12-30

Upgrade self-hosted relays separately. Stop the service and back up its configuration and data first. Sites on r0003 retain accounts and login sessions. For older sites with anonymous access, read the [v0.4.9 upgrade notes](https://github.com/H-Major/Curio/releases/tag/v0.4.9) first.

### Added

- Relay administrators can open a limited number of registration slots without invite codes on the Invite Codes page. Only successful registrations count. Once all slots are taken, registration requires an invite code again. While registration is open, the relay ignores codes submitted by older forms and assigns the default plan to everyone who signs up.
- The relay landing page can be published separately. Every ten minutes, the relay checks GitHub for the latest stable release and updates the version and download links once all six packages are available. If the check fails, it keeps the last verified version.
- [Deploy or update a standalone relay from source in one step](https://github.com/H-Major/Curio/blob/v0.4.10/app/remote/deploy/README.md#quick-deploy) using an SSH password or key. The deployment script backs up the relay before updating and rolls back if startup checks fail.

### Improved

- Opening settings or switching connections shows the saved model list immediately. The list refreshes periodically in the background. Model details retain native IDs, reasoning levels and known context window sizes.
- Image, file and search requests now follow the active harness’s actual capabilities, reducing unnecessary blocks when model catalog data is incomplete.
- The installer waits for short requests to finish and identifies any tasks that are still running or awaiting approval.

## [0.4.9] - 2026-12-30

**Stop the services and back up both your local instance and relay before upgrading.** On first startup, the new relay clears existing regular user accounts, sessions, usage records and individual plans. It preserves the site identity, administrators, shared plans, invite codes and their usage counts. Upgrade the relay first, then update clients. Existing users must register again. Older clients cannot sign in to the new relay. Reissue any exhausted invite codes. To roll back, restore the backup for the corresponding version.

### Changed

- Local HTTP access still requires no login. HTTPS uses only the local access password. Upgrading removes the local login email and keeps your password and workspace.
- Both the client and the web interface use invite codes for relay registration and a username and password for sign-in. The client fills in the default relay and also supports self-hosted sites. Add Connection in the computer menu opens remote settings directly. Pausing keeps you signed in. Signing out clears the session.

## [0.4.8] - 2026-12-30

**Stop the service and back up your instance data before upgrading.**

Upgrade self-hosted relays separately. Stop the relay and back up its configuration and entire private data directory first. The database upgrades automatically from r0001 to r0002 on first startup. Do not reinitialize it. To roll back, restore a backup matching the earlier version.

### Added

- Self-hosted relays now include a [web admin console](https://github.com/H-Major/Curio/blob/v0.4.8/app/remote/deploy/README.md#首次登录管理后台). Register the first administrator with a one-time key, then sign in to view the site overview and generate invite codes. If you use a reverse proxy, forward `/admin` and its subpaths.

### Fixed

- After switching harnesses in an existing conversation, the composer keeps the selected harness, model and reasoning level when you choose an input method candidate, clear and retype text, or remove the last attachment or star. Continuing to type after a draft autosaves also preserves the selection.

### Changed

- Check for Updates now opens a dedicated page from the bottom of the desktop settings menu. In a local browser, client updates remain under My Account.
- Desktop packages check for updates on startup and every hour while running. Opening or restoring the workspace or entering settings reuses results from the last ten minutes. You can still check manually.
- Landing page demos play once when fully visible and can replay after leaving and reentering the viewport. The download section shows stable or prerelease status beside the version.

## [0.4.7] - 2026-12-30

**Stop the service and back up your instance data before upgrading.**

### Added

- Remote connections are off by default. Once enabled, you can switch workspaces using computer tabs. Curio supports direct QUIC connections on the LAN and self-hosted HTTPS/WSS relays. Relays can meter monthly usage and throttle connections above the quota. See the [relay deployment guide](https://github.com/H-Major/Curio/blob/v0.4.7/app/remote/deploy/README.md).

## [0.4.6] - 2026-12-30

**Stop the service and back up your instance data before upgrading.** The personal database upgrades automatically to `0019`, preserving existing settings and response lengths for past tasks. Restore the matching backup to roll back. Users of older public packages must install this release manually first.

### Added

- Windows, macOS and Linux packages detect stable GitHub releases and download updates in the background by default. Check for updates or turn off automatic downloads under Settings → My Account → Client Updates. Self-hosted services keep their existing upgrade process.
- Controls to the right of Settings let you download manually, track progress and start installation. Curio asks before installing and keeps the current window and downloaded package if work is unfinished.
- The new Default response length adds no length instruction to the AI prompt. New accounts and resets use this option. Upgrades preserve your saved choice.

### Changed

- The landing page displays all four harnesses in one row and improves demo replay timing and voice demo status.

## [0.4.5] - 2026-12-29

**Prerelease.** Back up your instance data before installing over an existing version. Full validation of clean installs, upgrades and uninstalls on Windows and Linux is still pending.

### Added

- Development projects discover Git worktrees in the same repository, show files and Git status together and let you open a terminal in the directory you are viewing. Swipe left on a phone to open the conversation’s right sidebar. Sidebar lists fade at the edges. The landing page adds voice and Markdown demos.
- File delivery in development projects now lets you download the delivered version of a file via a short filename link in an answer. You can also download the current text from the editor. After initializing a repository in the terminal, switch back to the Git overview to see its latest state.
- Hold to record, then release to insert text, swipe up to cancel, or swipe right and release to send after transcription. You can slide back to the starting position before releasing.
- Delete standalone chats directly and undo within five seconds of confirmation. New conversations recover automatically from disconnects or brief rate limits without losing your input.

### Changed

- Mobile startup centers the Curio icon and name. Accidental double-tap zoom and text selection in drawers are less likely.
- External links can open the public landing page directly. The preview switcher now calls the Web view Desktop. Grouping FAQs separately makes Safari less likely to treat the page as an article.

### Fixed

- Importing the bundled Codex CLI on macOS now includes the Code Mode helper and package manifest, restoring file writes in development projects where only chat worked.
- In manual approval mode, OpenCode asks before writing files or running commands by default and respects existing native permission settings. Pending requests appear promptly. Rejected actions are excluded from the current turn’s changes.
- If the connection drops while creating or saving a draft, Curio checks server records first, preserves subsequent input and avoids duplicate writes.
- Fixed work mode validation in regular chat and request routing for some OpenCode models without tools. Model, audio, agent and routing errors now provide more detail.

## [0.4.4] - 2026-12-29

**Prerelease.** Back up your instance data before installing over an existing version. Full validation of clean installs, upgrades and uninstalls on Windows and Linux is still pending.

### Added

- Answers show statuses such as Replying, Searching the web and Reading attachments at the top. The terminal icon in Execution Details pulses gently while a task runs in a working directory.

### Changed

- Selecting text shows a neutral New Branch toolbar that follows the light or dark theme. Conversation status dots sit farther inside the sidebar. Voice input settings now explain where transcription runs in one sentence.
- Initial selection distinguishes detection in progress from missing installations for each harness. Settings immediately shows a page with back navigation, then loads content on demand. Model selections appear immediately and you can keep selecting while changes save.
- The landing page consolidates downloads, shows the 0.4.4 prerelease status and all six packages, and adds first-launch instructions for Windows and macOS.

### Fixed

- Harness settings keep existing connections and controls available during background checks. Late results no longer overwrite user actions. Reopening settings can show the most recent local scan first.

## [0.4.3] - 2026-12-28

**Prerelease.** Validation of clean installs, upgrades and uninstalls on Windows and Linux is ongoing. Back up your instance data before installing over an existing version.

### Added

- [Cross-platform packaging with GitHub Actions](https://github.com/H-Major/Curio/blob/v0.4.3/packaging/README.md#github-一键发布) publishes only the six packages and creates a draft release by default. Dry runs offer individual files or a complete bundle. Once published, packages are available directly from the release notes and README.
- Install via DMG on Apple Silicon running macOS 14 or later. Double-click to open the native window. All four harnesses support local connections, native conversations and local development projects for administrators.

### Changed

- The Windows installer and developer card are larger and adapt to available screen space. The welcome page previews the workspace. Installation creates a desktop shortcut with the Curio icon. Closing the installed desktop window minimizes it to the tray. Reopen it from the tray to resume in the same window.
- The workspace displays the first batch of conversations while loading the rest in the background. Restoring the window reuses completed initial checks. Open configuration from the workspace.
- Local connections appear as Codex Subscription or Google Subscription. Returning to connection settings reuses the list loaded for the current account.
- The top and bottom of the landing page link to downloads for all three platforms, with prerelease labels, download guidance and direct links. Windows recommends the .exe installer. Linux lists .deb first.
- During initial detection, you can select connections as soon as they are ready. Curio rechecks local connections that are still starting in the background.
- Harness Version Validation appears only in development mode.

### Fixed

- Regular chats on Windows, Linux and WSL can reuse a local Codex subscription login. Codex handles renewal. Even when the login file also contains an API key, only the selected subscription is used. Working directories remain separate. Codex may store conversation history locally.
- Fixed missing Code Mode host errors in regular Codex chats. When connecting automatically or selecting local Codex manually, Curio copies and verifies the host executable from the same package for use from the first chat.
- Fixed temporary failures to locate the matching executable and models after moving the Microsoft Store version of Codex to another drive.
- Fixed a Windows issue where an interrupted connection during setup could stop the site listener.
- Improved compatibility with local agy login detection, renewal of existing authorization and startup delays in Antigravity.

[Unreleased]: https://github.com/H-Major/Curio/compare/v0.5.15...main
[0.5.15]: https://github.com/H-Major/Curio/compare/v0.5.14...v0.5.15
