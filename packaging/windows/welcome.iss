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

procedure OpenAuthor(Sender: TObject);
var
  Code: Integer;
begin
  if not ShellExecAsOriginalUser('open', '{#AuthorURL}', '', '', SW_SHOWNORMAL, ewNoWait, Code) then
    MsgBox('{#AuthorURL}', mbInformation, MB_OK);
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
  Version: TNewStaticText;
  Card: TNewButton;
  Edge, Row, Size, W, H, CenterY, Inset: Integer;
begin
  Page := WizardForm.WelcomePage;
  Edge := WizardForm.InnerNotebook.Left;
  { Align the two side groups with the title and the outer action buttons. }
  CenterY := ScaleY(56);
  Inset := 0;
  Size := ScaleX(30);
  ExtractTemporaryFile('workspace.png');
  Card := TNewButton.Create(Page);
  Card.Parent := Page;
  Card.Caption := CustomMessage('Developer');
  Card.OnClick := @OpenAuthor;
  H := ScaleX(80);
  if IsDarkInstallMode then begin
    DeveloperImage := LoadArtwork('developer-' + ActiveLanguage + '.png');
    W := H * DeveloperImage.Width div DeveloperImage.Height;
    { The exported signature retains its 17px transparent padding at 88px high. }
    Inset := H * 17 div 88;
    StyleAction(Card, DeveloperCard);
  end else begin
    { Reserve room for the centered title beside the native text button. }
    W := ScaleX(258);
    if W > Page.Width div 2 - Edge - ScaleX(80) then
      W := Page.Width div 2 - Edge - ScaleX(80);
  end;
  Card.SetBounds(Page.Width - Edge - W + Inset, CenterY - H div 2, W, H);
  Row := CenterY - Size div 2;
  Picture(Page, 'curio.png', Edge, Row, Size, Size);
  Version := TNewStaticText.Create(Page);
  Version.Parent := Page;
  Version.Caption := 'v{#CurioVersion}';
  Version.Left := Edge + Size + ScaleX(8);
  Version.Top := CenterY - Version.Height div 2;
  if IsDarkInstallMode then begin
    Version.StyleElements := Version.StyleElements - [seFont];
    Version.Font.Color := BodyColor;
  end;

  with WizardForm.WelcomeLabel1 do begin
    AutoSize := False;
    Alignment := taCenter;
    Font.Size := 36;
    Font.Style := [fsBold];
    if IsDarkInstallMode then begin
      StyleElements := StyleElements - [seFont];
      Font.Color := $FFEAE1;
    end;
    SetBounds(Page.Width - Card.Left, CenterY - ScaleY(30),
      2 * Card.Left - Page.Width, ScaleY(60));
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

  { Fit the 14:9 workspace (16:10 frame with shadow padding) image below the title on the welcome page only. }
  W := Page.Width - 2 * Edge;
  H := W * 9 div 14;
  if H > Page.Height - Row then begin
    H := Page.Height - Row;
    W := H * 14 div 9;
  end;
  if H > 0 then
    Picture(Page, 'workspace.png', (Page.Width - W) div 2,
      Row + (Page.Height - Row - H) div 2, W, H);
end;
