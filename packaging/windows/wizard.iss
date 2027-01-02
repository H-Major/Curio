{ Included by curio.iss. Keep native controls for keyboard navigation and DPI scaling. }
var
  CurioTab, WebViewTab, CurioOnly: TNewButton;
  CurioOnlyRequested, InstallWebView: Boolean;
  HeaderHeight, HeadingTop: Integer;

procedure InstallCurioOnly(Sender: TObject);
begin
  CurioOnlyRequested := True;
  try
    WizardForm.NextButton.OnClick(WizardForm.NextButton);
  finally
    CurioOnlyRequested := False;
  end;
end;

procedure OpenPrivacyLink(Sender: TObject; const Link: String; LinkType: TSysLinkType);
var
  URL: String;
  Code: Integer;
begin
  if Link = 'privacy' then
    URL := 'https://aka.ms/privacy'
  else if Link = 'smartscreen' then
    URL := 'https://learn.microsoft.com/en-us/microsoft-edge/privacy-whitepaper#smartscreen'
  else Exit;
  if not ShellExecAsOriginalUser('open', URL, '', '', SW_SHOWNORMAL, ewNoWait, Code) then
    MsgBox(URL, mbInformation, MB_OK);
end;

procedure ShowTerms(Sender: TObject);
var
  FileName: String;
begin
  if (WebViewTab <> nil) and (Sender = WebViewTab) then FileName := 'webview2.txt' else FileName := 'LICENSE.txt';
  WizardForm.ReadyMemo.Lines.LoadFromFile(ExpandConstant('{tmp}\') + FileName);
  WizardForm.ReadyMemo.SelStart := 0;
  if CurioTab = nil then Exit;
  CurioTab.Enabled := Sender <> CurioTab;
  WebViewTab.Enabled := Sender <> WebViewTab;
  CurioTab.Invalidate;
  WebViewTab.Invalidate;
end;

function LicenseButton(X, W: Integer; Caption: String): TNewButton;
begin
  Result := TNewButton.Create(WizardForm.ReadyPage);
  Result.Parent := WizardForm.ReadyPage;
  Result.SetBounds(X, 0, W, ScaleY(32));
  Result.Caption := Caption;
  Result.OnClick := @ShowTerms;
end;

#if Ver >= EncodeVer(6, 7, 1)
#include "controls.iss"
#include "welcome.iss"

{ Place compact groups at the optical center. Dense pages use the full height. }
function GroupTop(Available, Content: Integer): Integer;
begin
  Result := Available * 382 div 1000 - Content div 2;
  if Result < 0 then Result := 0;
end;

procedure PositionPage(PageID: Integer);
var
  Offset: Integer;
begin
  Offset := 0;
  with WizardForm do begin
    if PageID = wpSelectDir then
      Offset := GroupTop(OuterNotebook.Height, HeaderHeight + DiskSpaceLabel.Top + DiskSpaceLabel.Height)
    else if (PageID = wpInstalling) and IsDarkInstallMode then
      Offset := GroupTop(OuterNotebook.Height, HeaderHeight + ProgressGauge.Top + ProgressGauge.Height);
    MainPanel.Height := HeaderHeight + Offset;
    PageNameLabel.Top := HeadingTop + Offset;
    PageDescriptionLabel.Top := PageNameLabel.Top + PageNameLabel.Height;
    InnerNotebook.Top := MainPanel.Height;
  end;
end;

procedure SetHero(Page: TNewNotebookPage; Heading, Description: TNewStaticText);
var
  Size, Row: Integer;
begin
  Size := ScaleX(58);
  Heading.AutoSize := False;
  Heading.Alignment := taCenter;
  Heading.Font.Size := 24;
  Heading.Width := Page.Width;
  Heading.Height := ScaleY(40);
  Description.AutoSize := False;
  Description.Alignment := taCenter;
  Description.Font.Size := 11;
  Description.Width := Page.Width - ScaleX(40);
  Description.AdjustHeight;
  Row := GroupTop(Page.Height, Size + ScaleY(20) + Heading.Height + Description.Height);
  Picture(Page, 'curio.png', (Page.Width - Size) div 2, Row, Size, Size);
  Heading.Left := 0;
  Heading.Top := Row + Size + ScaleY(12);
  Description.Left := ScaleX(20);
  Description.Top := Heading.Top + Heading.Height + ScaleY(8);
end;

#endif

procedure LayoutFolder;
var
  Row: Integer;
begin
  with WizardForm do begin
    { The built-in folder picker still validates and writes DirEdit. }
    SelectDirBitmapImage.Hide;
    SelectDirLabel.Font.Style := [fsBold];
    SelectDirLabel.SetBounds(0, ScaleY(10), SelectDirPage.Width, ScaleY(20));
    DirEdit.ReadOnly := True;
    DirEdit.AutoSelect := False;
    DirEdit.Font.Size := 10;
    DirBrowseButton.Width := ScaleX(112);
    DirBrowseButton.Left := SelectDirPage.Width - DirBrowseButton.Width;
    Row := SelectDirLabel.Top + SelectDirLabel.Height + ScaleY(8);
    DirEdit.Width := DirBrowseButton.Left - ScaleX(10);
    DirEdit.Top := Row + (ScaleY(40) - DirEdit.Height) div 2;
    DirBrowseButton.Top := Row;
    DirBrowseButton.Height := ScaleY(40);
#if Ver >= EncodeVer(6, 7, 1)
    if IsDarkInstallMode then begin
      DirEdit.StyleElements := [];
      DirEdit.Color := SurfaceColor;
      DirEdit.Font.Color := BodyColor;
      DirEdit.BorderStyle := bsNone;
      FrameField(DirEdit, 0, Row, DirEdit.Width, DirBrowseButton.Height);
      DirEdit.Top := Row + (DirBrowseButton.Height - DirEdit.Height) div 2;
    end;
#endif
    SelectDirBrowseLabel.Top := Row + DirBrowseButton.Height + ScaleY(12);
    DiskSpaceLabel.Top := SelectDirBrowseLabel.Top + ScaleY(30);
  end;
end;

{ Reuse the last confirmation page so a single explicit action accepts the
  terms and starts installation. The two original texts stay independent. }
procedure LayoutTerms;
var
  Row, Bottom: Integer;
  PrivacyNotice: TNewLinkLabel;
begin
  ExtractTemporaryFile('LICENSE.txt');
  with WizardForm do begin
    ReadyLabel.Hide;
    ReadyMemo.WordWrap := True;
    ReadyMemo.ScrollBars := ssVertical;
    Row := 0;
    Bottom := ReadyPage.Height;
    if not WebViewInstalled then begin
      ExtractTemporaryFile('webview2.txt');
      CurioTab := LicenseButton(0, ScaleX(156), CustomMessage('CurioTerms'));
      WebViewTab := LicenseButton(CurioTab.Width + ScaleX(6), ScaleX(172), CustomMessage('WebViewTerms'));
      Row := CurioTab.Height + ScaleY(7);
      CurioOnly := TNewButton.Create(WizardForm);
      CurioOnly.Parent := WizardForm;
      CurioOnly.Caption := CustomMessage('CurioOnly');
      CurioOnly.OnClick := @InstallCurioOnly;
      CurioOnly.Hide;

      PrivacyNotice := TNewLinkLabel.Create(ReadyPage);
      PrivacyNotice.Parent := ReadyPage;
      PrivacyNotice.AutoSize := False;
#if Ver >= EncodeVer(6, 6, 0)
      PrivacyNotice.UseVisualStyle := HighContrastActive;
#endif
      PrivacyNotice.OnLinkClick := @OpenPrivacyLink;
      PrivacyNotice.Width := ReadyPage.Width;
      PrivacyNotice.Caption := CustomMessage('WebViewNotice');
      PrivacyNotice.AdjustHeight;
      PrivacyNotice.Top := ReadyPage.Height - PrivacyNotice.Height;
      Bottom := PrivacyNotice.Top - ScaleY(8);
    end;
    ReadyMemo.SetBounds(0, Row, ReadyPage.Width, Bottom - Row);
#if Ver >= EncodeVer(6, 7, 1)
    if IsDarkInstallMode then begin
      ReadyMemo.StyleElements := [];
      ReadyMemo.Color := SurfaceColor;
      ReadyMemo.Font.Color := BodyColor;
      ReadyMemo.Font.Name := 'Segoe UI';
      ReadyMemo.Font.Size := 10;
      ReadyMemo.BorderStyle := bsNone;
      FrameField(ReadyMemo, 0, Row, ReadyPage.Width, ReadyMemo.Height);
      LayoutReader;
      if PrivacyNotice <> nil then begin
        PrivacyNotice.StyleElements := PrivacyNotice.StyleElements - [seFont];
        PrivacyNotice.Font.Color := BodyColor;
      end;
    end;
#endif
  end;
end;

type
  TMonitorWorkArea = record
    Size, Left, Top, Right, Bottom: Integer;
    WorkLeft, WorkTop, WorkRight, WorkBottom, Flags: Integer;
  end;

function MonitorFromWindow(Wnd, Flags: LongWord): LongWord;
  external 'MonitorFromWindow@user32.dll stdcall';
function GetMonitorInfo(Monitor: LongWord; var Info: TMonitorWorkArea): Boolean;
  external 'GetMonitorInfoW@user32.dll stdcall';

procedure EnlargeWizard;
var
  Info: TMonitorWorkArea;
  Scale, MaxX, MaxY: Integer;
begin
  { WizardSizePercent already uses the maximum height. Scale both axes
    by 1.118 * sqrt(1.30), limited to the available monitor area. }
  Info.Size := SizeOf(Info);
  with WizardForm do begin
    if not GetMonitorInfo(MonitorFromWindow(Handle, 2), Info) then Exit;
    Scale := 1275;
    MaxX := (Info.WorkRight - Info.WorkLeft) * 1000 div Width;
    MaxY := (Info.WorkBottom - Info.WorkTop) * 1000 div Height;
    if Scale > MaxX then Scale := MaxX;
    if Scale > MaxY then Scale := MaxY;
    if Scale > 1000 then
      SetBounds(Left, Top, (Width * Scale + 500) div 1000, (Height * Scale + 500) div 1000);
  end;
end;

procedure InitializeWizard;
var
  RightEdge, Row, H: Integer;
begin
  if WizardSilent then begin
    InstallWebView := ExpandConstant('{param:INSTALLWEBVIEW2|0}') = '1';
#if Ver >= EncodeVer(6, 7, 1)
    { /SILENT updates still show the installing page. }
    if (UpdateId <> '') and IsDarkInstallMode then LayoutProgress;
#endif
    Exit;
  end;
  EnlargeWizard;
  with WizardForm do begin
#if Ver >= EncodeVer(6, 7, 1)
    ExtractTemporaryFile('curio.png');
    WizardBitmapImage.Hide;
    WizardBitmapImage2.Hide;
    WizardSmallBitmapImage.Hide;
#endif
    OuterNotebook.Height := ClientHeight - ScaleY(62);
    InnerNotebook.Height := OuterNotebook.Height - InnerNotebook.Top - ScaleY(8);
#if Ver >= EncodeVer(6, 7, 1)
    Welcome;
#endif
    HeaderHeight := InnerNotebook.Top;
    HeadingTop := PageNameLabel.Top;
    MainPanel.Height := HeaderHeight;
    PageNameLabel.Left := InnerNotebook.Left;
    PageNameLabel.Font.Size := 16;
    PageNameLabel.Height := ScaleY(32);
    PageDescriptionLabel.Height := ScaleY(32);
    PageDescriptionLabel.Left := PageNameLabel.Left;
    PageDescriptionLabel.Top := PageNameLabel.Top + PageNameLabel.Height;
    PageDescriptionLabel.Width := MainPanel.Width - 2 * PageNameLabel.Left;

    LayoutFolder;
    LayoutTerms;
    { Keep the primary action in the same position on every page. }
    H := ScaleY(40);
    Row := ClientHeight - H - ScaleY(13);
    RightEdge := ClientWidth - InnerNotebook.Left;
    CancelButton.SetBounds(InnerNotebook.Left, Row, ScaleX(80), H);
    NextButton.SetBounds(RightEdge - ScaleX(152), Row, ScaleX(152), H);
    NextButton.Font.Style := [fsBold];
    BackButton.SetBounds(NextButton.Left - ScaleX(108), Row, ScaleX(96), H);
    if CurioOnly <> nil then
      CurioOnly.SetBounds(NextButton.Left - ScaleX(142), Row, ScaleX(132), H);
#if Ver >= EncodeVer(6, 7, 1)
    if IsDarkInstallMode then begin
      NextButton.StyleElements := [];
      NextButton.Font.Color := $111111;
      StyleAction(NextButton, Primary);
      StyleAction(CancelButton, Secondary);
      StyleAction(BackButton, Secondary);
      StyleAction(DirBrowseButton, Secondary);
      if WebViewTab <> nil then begin
        StyleAction(CurioTab, LicenseTab);
        StyleAction(WebViewTab, LicenseTab);
        StyleAction(CurioOnly, Secondary);
      end;
      LayoutProgress;
    end;
#endif
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if WizardSilent then Exit;
#if Ver >= EncodeVer(6, 7, 1)
  PositionPage(CurPageID);
#endif
  with WizardForm do begin
    if CurioOnly <> nil then begin
      CurioOnly.Visible := CurPageID = wpReady;
      if CurioOnly.Visible then begin
        BackButton.Left := CurioOnly.Left - ScaleX(108);
        PageDescriptionLabel.Caption := CustomMessage('WebViewOffer');
      end else
        BackButton.Left := NextButton.Left - ScaleX(108);
    end;
    if CurPageID = wpReady then begin
      if WebViewTab = nil then PageNameLabel.Caption := 'AGPL-3.0';
      ShowTerms(CurioTab);
    end;
    if (CurPageID = wpWelcome) or (CurPageID = wpSelectDir) or (CurPageID = wpReady) then
      ActiveControl := NextButton;
    if CurPageID = wpFinished then begin
      if YesRadio.Visible then
        NextButton.Caption := SetupMessage(msgButtonOK);
#if Ver >= EncodeVer(6, 7, 1)
      if not YesRadio.Visible then
        SetHero(FinishedPage, FinishedHeadingLabel, FinishedLabel);
#endif
    end;
  end;
end;
