procedure OpenProject(Sender: TObject);
var
  Code: Integer;
begin
  if not ShellExecAsOriginalUser('open', '{#ProjectURL}', '', '', SW_SHOWNORMAL, ewNoWait, Code) then
    MsgBox('{#ProjectURL}', mbInformation, MB_OK);
end;

procedure Picture(Page: TNewNotebookPage; Name: String; X, Y, W, H: Integer);
var
  Image: TBitmapImage;
begin
  Image := TBitmapImage.Create(Page);
  Image.Parent := Page;
  Image.BackColor := clNone;
  Image.Stretch := True;
  Image.SetBounds(X, Y, W, H);
  Image.PngImage.LoadFromFile(ExpandConstant('{tmp}\') + Name);
end;

procedure Preview(Page: TNewNotebookPage; Top, Width: Integer);
var
  Height: Integer;
begin
  Height := Width * 10 div 19;
  if Height > Page.Height - Top then begin
    Height := Page.Height - Top;
    Width := Height * 19 div 10;
  end;
  if Height > 0 then
    Picture(Page, 'workspace.png', (Page.Width - Width) div 2,
      Top + (Page.Height - Top - Height) div 2, Width, Height);
end;

procedure Welcome;
var
  Page: TNewNotebookPage;
  Version, Author: TNewStaticText;
  Project: TNewButton;
  Edge, Row, Size: Integer;
begin
  Page := WizardForm.WelcomePage;
  Edge := WizardForm.InnerNotebook.Left;
  Row := ScaleY(20);
  Size := ScaleX(34);
  ExtractTemporaryFile('avatar.png');
  ExtractTemporaryFile('workspace.png');
  Picture(Page, 'curio.png', Edge, Row, Size, Size);
  with WizardForm.WelcomeLabel1 do begin
    AutoSize := False;
    Font.Size := 19;
    SetBounds(Edge + Size + ScaleX(8), Row + ScaleY(1), ScaleX(68), Size);
  end;
  Version := TNewStaticText.Create(Page);
  Version.Parent := Page;
  Version.Caption := 'v{#CurioVersion}';
  Version.Font.Size := 10;
  Version.Left := WizardForm.WelcomeLabel1.Left + WizardForm.WelcomeLabel1.Width + ScaleX(2);
  Version.Top := Row + (Size - Version.Height) div 2 + ScaleY(4);
  if IsDarkInstallMode then begin
    Version.StyleElements := Version.StyleElements - [seFont];
    Version.Font.Color := BodyColor;
  end;
  Project := TNewButton.Create(Page);
  Project.Parent := Page;
  Project.Caption := 'GitHub ↗';
  Project.SetBounds(Page.Width - Edge - ScaleX(100), Row, ScaleX(100), Size);
  Project.OnClick := @OpenProject;
  if IsDarkInstallMode then begin
    GitHubMark := LoadArtwork('github.png');
    StyleAction(Project, Repository);
  end;
  Author := TNewStaticText.Create(Page);
  Author.Parent := Page;
  Author.Caption := 'Glenn';
  Author.Font.Size := 11;
  Author.Font.Style := [fsBold];
  Author.Left := Project.Left - ScaleX(14) - Author.Width;
  Author.Top := Row + (Size - Author.Height) div 2;
  Picture(Page, 'avatar.png', Author.Left - ScaleX(34), Row + (Size - ScaleX(27)) div 2,
    ScaleX(27), ScaleX(27));
  with WizardForm.WelcomeLabel2 do begin
    AutoSize := False;
    Alignment := taCenter;
    Caption := CustomMessage('WorkspaceTitle');
    Font.Size := 18;
    Font.Style := [fsBold];
    SetBounds(0, Row + Size + ScaleY(20), Page.Width, ScaleY(36));
    Preview(Page, Top + Height, Page.Width * 88 div 100);
  end;
end;
