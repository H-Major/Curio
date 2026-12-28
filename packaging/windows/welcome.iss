function LoadArtwork(Name: String): TBitmap;
var
  PNG: TPngImage;
begin
  PNG := TPngImage.Create;
  try
    ExtractTemporaryFile(Name);
    PNG.LoadFromFile(ExpandConstant('{tmp}\') + Name);
    Result := TBitmap.Create;
    Result.Assign(PNG);
  finally
    PNG.Free;
  end;
end;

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

procedure Welcome;
var
  Page: TNewNotebookPage;
  Version, Author: TNewStaticText;
  Project: TNewButton;
  Edge, Row, Size, Avatar, W, H: Integer;
begin
  Page := WizardForm.WelcomePage;
  Edge := WizardForm.InnerNotebook.Left;
  Row := ScaleY(18);
  Size := ScaleX(30);
  Avatar := ScaleX(19);
  ExtractTemporaryFile('avatar.png');
  ExtractTemporaryFile('workspace.png');
  Picture(Page, 'curio.png', Edge, Row, Size, Size);
  Version := TNewStaticText.Create(Page);
  Version.Parent := Page;
  Version.Caption := 'v{#CurioVersion}';
  Version.Left := Edge + Size + ScaleX(8);
  Version.Top := Row + (Size - Version.Height) div 2;
  Project := TNewButton.Create(Page);
  Project.Parent := Page;
  Project.Caption := 'GitHub ↗';
  Project.SetBounds(Page.Width - Edge - ScaleX(104), Row, ScaleX(104), Size);
  Project.OnClick := @OpenProject;
  if IsDarkInstallMode then begin
    GitHubMark := LoadArtwork('github.png');
    StyleAction(Project, Repository);
  end;
  Author := TNewStaticText.Create(Page);
  Author.Parent := Page;
  Author.Caption := 'Glenn';
  if IsDarkInstallMode then begin
    Version.StyleElements := Version.StyleElements - [seFont];
    Version.Font.Color := BodyColor;
    Author.StyleElements := Author.StyleElements - [seFont];
    Author.Font.Color := BodyColor;
  end;
  Author.Left := Project.Left - ScaleX(14) - Author.Width;
  Author.Top := Row + (Size - Author.Height) div 2;
  Picture(Page, 'avatar.png', Author.Left - Avatar - ScaleX(5),
    Row + (Size - Avatar) div 2, Avatar, Avatar);

  with WizardForm.WelcomeLabel1 do begin
    AutoSize := False;
    Alignment := taCenter;
    Font.Size := 36;
    Font.Style := [fsBold];
    if IsDarkInstallMode then begin
      StyleElements := StyleElements - [seFont];
      Font.Color := $FFEAE1;
    end;
    SetBounds(Page.Width div 4, ScaleY(26), Page.Width div 2, ScaleY(60));
  end;
  with WizardForm.WelcomeLabel2 do begin
    AutoSize := False;
    Alignment := taCenter;
    Caption := CustomMessage('WorkspaceTitle');
    Font.Size := 12;
    SetBounds(0, WizardForm.WelcomeLabel1.Top + WizardForm.WelcomeLabel1.Height,
      Page.Width, ScaleY(24));
    Row := Top + Height + ScaleY(6);
  end;

  { Fit the 19:10 workspace image below the title on the welcome page only. }
  W := Page.Width - 2 * Edge;
  H := W * 10 div 19;
  if H > Page.Height - Row then begin
    H := Page.Height - Row;
    W := H * 19 div 10;
  end;
  if H > 0 then
    Picture(Page, 'workspace.png', (Page.Width - W) div 2,
      Row + (Page.Height - Row - H) div 2, W, H);
end;
