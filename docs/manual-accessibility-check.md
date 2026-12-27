# Manual accessibility check

Automated tests cannot tell whether the page makes sense when it is only heard. This check is done by a person, once with VoiceOver and once with NVDA, before the page goes live and after every larger change.

## Preparation

1. Start the page: `python3 -m http.server -d page 8765`
2. Open `http://localhost:8765/#demo-key-0123456789abcdef` (demo mode, nothing is sent, published or deleted)
3. Have a recording of a few minutes ready, and one file that is not audio (a PDF)
4. Put the mouse aside. Use only the keyboard.
5. Make the window at least 1300 px wide, except where a step says otherwise.

| Screen reader | Browser | Start | Next element | Next heading | Next form field | List of headings |
|---|---|---|---|---|---|---|
| VoiceOver (macOS) | Safari | Cmd + F5 | Ctrl + Option + Right | Ctrl + Option + Cmd + H | Tab | Ctrl + Option + U |
| NVDA (Windows) | Firefox or Chrome | Ctrl + Alt + N | Down | H | F or Tab | Insert + F7 |

In a demo upload the show is processed after 4 seconds and published after 8 seconds. Mark each line with pass or fail. For a fail, note what was spoken.

## 1. Orientation and list of shows

- [ ] Open the page. Its title is spoken and says what the page is for
- [ ] Press Tab once. "Skip to the details" is the first stop, and Enter moves to the selected show
- [ ] The top bar says whose link it is ("Link for" and a name)
- [ ] Open the list of headings. It holds "ChuntFM uploads", "Your shows", and the name of the selected entry
- [ ] Move through the list. Each entry speaks name, date and "Status:" with the status in words
- [ ] Select an entry. Focus moves to its heading, and name and status are spoken
- [ ] Back in the list, the selected entry is announced as current
- [ ] Press the logo. The scene is spoken, and focus stays on the logo
- [ ] Open the page in a private window without `#...`. The page says that the personal link is needed and names the contact address

## 2. New upload

- [ ] Go to "Audio file". Name, "required" and the accepted formats are spoken
- [ ] Before a file is chosen, "Sound" is announced as unavailable, and its text says to choose a file first
- [ ] Choose the recording. Size and length are spoken without moving focus, and nothing starts to play
- [ ] Choose the PDF. The error is spoken in words. Choose the recording again
- [ ] Choose an entry under "Recently aired". Name and date are filled in, and this is spoken
- [ ] Read on to "Published as". It holds the complete name and its length in characters
- [ ] Each field speaks its label, whether it is required, and its hint
- [ ] The hint of "Tags" says to use commas. The hint of "Tracklist" explains the format with an example

## 3. Sound panel and player

- [ ] Press "Sound". It is announced as collapsed before, focus moves to the heading "Sound"
- [ ] The player is announced as a group, "Listen and cut"
- [ ] The jump buttons are spoken with their meaning ("back 10 seconds"), not only as a number
- [ ] Press Play. The button is now named "Pause". While sound plays, the screen reader stays usable
- [ ] Press "Stop sound". All sound stops at once, and this is spoken
- [ ] Move "Position" with the arrow keys. The value is spoken as a time ("0:10 of 3:20"), not as a bare number
- [ ] Press "Start here" and "End here". The new times are spoken
- [ ] Type a wrong time as start and leave the field. The problem is spoken in words
- [ ] "Start jingle" and "End jingle" speak their label and the selected jingle
- [ ] Press "Preview start". It says what is playing, and that the preview is over at the end
- [ ] Press "Close". Sound stops, focus returns to "Sound", and its text lists the changes

## 4. Different name panel

- [ ] Press "Use a different name". Focus moves to the heading "Different name", and the text explains why the standard name is preferred
- [ ] Tick the checkbox. The field "Complete name" is the next stop and holds the standard name
- [ ] Type in the field. The number of characters is not spoken after every key, but it can be read below the field
- [ ] Empty the field, close the panel. The text of the button names the error
- [ ] Untick the checkbox. "Published as" holds the standard name again

## 5. Errors and check view

- [ ] Empty the show name and press "Check your show". Focus moves to the list of problems, and their number is spoken
- [ ] Follow a link in the list. Focus is on the field, and the error is spoken with the label
- [ ] Nothing that was entered is lost
- [ ] Correct the errors and press "Check your show". Focus moves to the heading "Check your show"
- [ ] Each value can be read with its name, and each "Change" button says what it changes
- [ ] Press "Change" for the sound. The Sound panel opens, and focus is in the field "Start"

## 6. Upload and status

- [ ] Press "Upload". The start is spoken, and focus is on the heading "Uploading your show"
- [ ] Progress is spoken at each 10 percent, not more often
- [ ] The three steps are read in order with "Done", "Now" or "Next"
- [ ] The end is spoken, with the notes that processing takes about an hour, that the page may be closed, and that the recording should be kept
- [ ] Repeat with `?demo=fail-part` before the `#`. The page says that the connection is lost and that the upload continues by itself
- [ ] Start another upload with a long recording and press "Cancel upload". The question is spoken, and focus is on "Keep uploading". The upload goes on
- [ ] Press "Keep uploading". Focus is back on "Cancel upload"
- [ ] Press "Cancel upload" again and confirm. "Upload cancelled." is spoken, focus is on the heading of the draft, and all details are still there
- [ ] Repeat with `?demo=no-cancel` before the `#`. The page says that the station could not be told and that the upload expires by itself
- [ ] Select the show and press "Check status". The new status is spoken
- [ ] Repeat an upload with `?demo=needs-approval` before the `#`. The step "Approval" is read as "Now", and one sentence says that the station has to approve the show
- [ ] Repeat with `?demo=mixcloud-refuses`. The status is "Not on Mixcloud", and the reason follows in words
- [ ] Press "Copy edit link". The confirmation is spoken

## 7. Correction

- [ ] Open a published show and press "Edit details". Focus moves to the heading "Edit details", and the fields hold the current details
- [ ] Press "Cancel". This is spoken, and focus returns to the heading of the show
- [ ] With `?demo=correction-waits` before the `#`, send changes. "Edit details" is gone, and the page says when editing is possible again
- [ ] Change the description and press "Send changes". This is confirmed by speech, with the note that it can take about an hour

## 8. Delete and withdraw

- [ ] Open a published show and press "Delete show". Focus moves to the heading "Delete show", and the name of the show follows
- [ ] Both checkboxes are announced as not ticked, inside the group "What should be removed?", with their notes. It is clear that removing from Mixcloud cannot be undone
- [ ] Press "Request deletion" in the panel without filling in anything. Focus moves to the first checkbox, and the error is spoken
- [ ] Tick one box, type a wrong word, press "Request deletion". Focus moves to the text field, and the error is spoken
- [ ] Press "Cancel". Focus returns to "Delete show", and the show is still published
- [ ] Open the panel again. It is empty. Tick both boxes, type DELETE, press "Request deletion". The request is confirmed by speech, and focus is on the heading of the show
- [ ] The page says that the station has to approve the deletion and that nothing is removed before that
- [ ] After 5 seconds press "Check status". It is spoken that the station approved. After 5 more seconds press it again. The result and the places are spoken
- [ ] Press "Remove from this list". This is spoken, and focus is on "Your shows"
- [ ] Upload another demo show and open it within 8 seconds. The button reads "Withdraw upload". Withdraw it. The page says that the show will not be published
- [ ] In the panel for withdrawing, the close button is named "Close without withdrawing"
- [ ] Open that panel while the show is processed and wait until it is published (up to a minute). The panel closes, the change is spoken, and focus is on the heading of the show
- [ ] Remove a show only from the restream archive. The new status names the place that is left, and the panel offers only this place
- [ ] Repeat a deletion with `?demo=refuse-deletion` before the `#`. The show is published again, and the refusal and its reason are spoken
- [ ] Repeat a deletion with `?demo=no-delete` before the `#`. The refusal is spoken in words

## 9. Phone layout

Use a phone with its own screen reader, or a window 375 px wide.

- [ ] The list of shows is the first screen. Select a show. It opens as its own screen, and focus is on its heading
- [ ] "Back to your shows" and the Back button of the browser lead to the list
- [ ] Open "Sound". It is a screen of its own, and "Done" leads back to the button "Sound"
- [ ] Open "Delete show". It is a screen of its own, and "Cancel" leads back
- [ ] The main button at the bottom never covers the field that is being edited, also with the keyboard of the phone open
- [ ] All buttons are easy to hit with a thumb, including the seven buttons of the player

## 10. High-contrast mode

Use a Windows contrast theme, or "Increase contrast" on macOS.

- [ ] All buttons and fields have a visible border, and the focus frame is visible everywhere
- [ ] The selected show, the main button and an open panel can be told apart from the rest
- [ ] Position, start and end of the player can be read, at least as text
- [ ] Ticked and unticked checkboxes can be told apart

## 11. Without a screen reader

- [ ] Whole run with the keyboard only. Focus is always visible and never gets stuck. List, content and panel can be scrolled with the arrow keys
- [ ] Browser zoom at 400 percent, window 1280 px wide. No sideways scrolling, nothing is cut off
- [ ] Dark and light theme. All text is easy to read
- [ ] Voice control ("click Check your show", "click minus 10") reaches every button by the words that are visible on it

## 12. Admin page

Open `http://localhost:8765/admin/#demo-admin-0123456789abcdef` (demo mode, nothing is sent or deleted). The demo password is `correct horse battery staple`.

Login and lock

- [ ] The title says that this is the station's page. Focus is on "Password", and the hint with the minimum length is spoken
- [ ] The part after `#` is gone from the address bar
- [ ] Enter a short password, then a long wrong one. Each time the error is spoken and focus is on the field. The error does not say whether the link or the password is wrong
- [ ] "Show password" is announced as a checkbox, and the password can be read afterwards
- [ ] Log in. The login is confirmed by speech, and focus is on "Overview"
- [ ] Press "Lock". The lock and its reason are spoken, and focus is on the password field. No show or host can be found in the page
- [ ] Reload the page. The password is asked again
- [ ] Leave the page alone for 28 minutes. The warning is spoken, and "Stay logged in" can be reached with Tab. After 30 minutes the page is locked, and this is spoken

Requests

- [ ] The three sections speak their name and what waits there. The current one is announced as current
- [ ] Each request speaks name, host, places or length, and the time
- [ ] Open a deletion request. Focus is on the heading of the panel. All details are read as pairs of name and value
- [ ] Press "Approve deletion". The question with the name and the places is spoken, and it is clear that this cannot be undone. Escape and "Cancel" lead back to the button
- [ ] Approve it. The result is spoken, the request is gone, and focus is on "Requests"
- [ ] Refuse the waiting show with a reason. The result is spoken

Shows and hosts

- [ ] Each show speaks its name, "Status:" with the status in words, host, time and reason
- [ ] The hosts are read as a table. Moving through the cells speaks the header of the column. Repeat this in a window 375 px wide
- [ ] Add a host without a name, then with a name that exists. Both errors are spoken at the field
- [ ] Add a host with a new name. Focus is on the heading of the new host
- [ ] Press "Show link". The button changes to "Hide link", and the link can be read. Close the panel and open it again. The link is hidden
- [ ] "Copy link", "Renew link", "Send link by mail" and "Revoke link" each confirm the result by speech. The last three ask first
- [ ] With `?demo=mail-limit` before the `#`, sending is refused in words

Without a screen reader

- [ ] The whole page works with the keyboard only, and with a thumb on a phone
- [ ] On a phone overview, section and panel are one screen each, and the Back button leads through them
- [ ] In high-contrast mode the current section, the open request and the open host can be told apart from the rest
