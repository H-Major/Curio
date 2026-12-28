{ The controls keep their native command, focus, tab and accessibility behavior.
  Paint only the surface. Downsample geometry at 4x, then draw text at native DPI. }
type
  TPaintInfo = record
    DC, Erase, Left, Top, Right, Bottom, Restore, Update: Integer;
    Reserved: array[0..31] of Byte;
  end;

function SetWindowSubclass(Wnd, Proc, ID, Data: LongWord): Boolean;
  external 'SetWindowSubclass@comctl32.dll stdcall';
function RemoveWindowSubclass(Wnd, Proc, ID: LongWord): Boolean;
  external 'RemoveWindowSubclass@comctl32.dll stdcall';
function DefSubclassProc(Wnd, Msg, WParam, LParam: LongWord): LongWord;
  external 'DefSubclassProc@comctl32.dll stdcall';
function BeginPaint(Wnd: Integer; var Info: TPaintInfo): Integer;
  external 'BeginPaint@user32.dll stdcall';
function EndPaint(Wnd: Integer; var Info: TPaintInfo): Boolean;
  external 'EndPaint@user32.dll stdcall';
function DrawThemeParentBackground(Wnd, DC, Rect: Integer): Integer;
  external 'DrawThemeParentBackground@uxtheme.dll stdcall';
function SetStretchBltMode(DC, Mode: Integer): Integer;
  external 'SetStretchBltMode@gdi32.dll stdcall';
function StretchBlt(DC, X, Y, W, H, Source, SX, SY, SW, SH, Rop: Integer): Boolean;
  external 'StretchBlt@gdi32.dll stdcall';

const
  SurfaceColor = $211711;
  BodyColor = $ECD6CC;
  Supersample = 4;
type
  TSurface = (Primary, Secondary, LicenseTab, Field, Progress);
var
  PaintProc, ScrollProc: LongWord;
  Surfaces: array of TWinControl;
  Kinds: array of TSurface;
  InstallPercent: TNewStaticText;
  Percent: Integer;

{ Draw the reading pane's native scrollbar at the system thumb position.
  Windows retains hit-testing, dragging, wheel and keyboard behavior. }
type
  TBarInfo = record
    Size, Left, Top, Right, Bottom, Arrow, ThumbTop, ThumbBottom, Reserved: Integer;
    States: array[0..5] of Integer;
  end;

function GetScrollBarInfo(Wnd, Obj: Integer; var Bar: TBarInfo): Boolean;
  external 'GetScrollBarInfo@user32.dll stdcall';
function GetWindowDC(Wnd: Integer): Integer;
  external 'GetWindowDC@user32.dll stdcall';
function ReleaseDC(Wnd, DC: Integer): Integer;
  external 'ReleaseDC@user32.dll stdcall';

procedure PaintReaderScroll(Wnd, DC: Integer);
var
  Bar: TBarInfo;
  Track: TBitmap;
  W, H, X: Integer;
begin
  Bar.Size := SizeOf(Bar);
  if not GetScrollBarInfo(Wnd, -5, Bar) then Exit; { OBJID_VSCROLL }
  W := Bar.Right - Bar.Left;
  H := Bar.Bottom - Bar.Top;
  if (W <= 0) or (H <= 0) or (Bar.ThumbBottom <= Bar.ThumbTop) then Exit;
  Track := TBitmap.Create;
  try
    Track.Width := W * Supersample;
    Track.Height := H * Supersample;
    X := (Track.Width - ScaleX(6) * Supersample) div 2;
    with Track.Canvas do begin
      Pen.Style := psClear;
      Brush.Color := SurfaceColor;
      Rectangle(0, 0, Track.Width + 1, Track.Height + 1);
      Brush.Color := $3E3026;
      RoundRect(X, 0, Track.Width-X, Track.Height, Track.Width, Track.Width);
      Brush.Color := $CEB29D;
      RoundRect(X, Bar.ThumbTop * Supersample, Track.Width-X,
        Bar.ThumbBottom * Supersample, Track.Width, Track.Width);
    end;
    SetStretchBltMode(DC, 4);
    StretchBlt(DC, WizardForm.ReadyMemo.Width-W, 0, W, H,
      Track.Canvas.Handle, 0, 0, Track.Width, Track.Height, $CC0020);
  finally
    Track.Free;
  end;
end;

function ReaderProc(Wnd, Msg, WParam, LParam, ID, Data: LongWord): LongWord;
var
  DC: Integer;
begin
  Result := DefSubclassProc(Wnd, Msg, WParam, LParam);
  case Msg of
    $317: PaintReaderScroll(Wnd, WParam); { WM_PRINT }
    $F, $85, $115, $20A, $A0, $A2: begin
      DC := GetWindowDC(Wnd);
      try
        PaintReaderScroll(Wnd, DC);
      finally
        ReleaseDC(Wnd, DC);
      end;
    end;
  end;
end;

procedure Pill(Canvas: TCanvas; W, H, Inset: Integer; Color: TColor);
begin
  Canvas.Brush.Color := Color;
  Canvas.RoundRect(Inset, Inset, W - Inset, H - Inset, H, H);
end;

function ButtonFace(Button: TNewButton; Kind: TSurface; Mask: TBitmap): TColor;
var
  Fill: TColor;
  State, W, H, D: Integer;
begin
  W := Mask.Width;
  H := Mask.Height;
  D := ScaleX(2) * Supersample;
  State := SendMessage(Button.Handle, $F2, 0, 0); { BM_GETSTATE }
  if Kind = Primary then begin
    Fill := clWhite;
    Result := $111111;
    if (State and $200) <> 0 then Fill := $F5EEE9;
    if (State and 4) <> 0 then Fill := $FFDCC4;
  end else begin
    Fill := $33271F;
    Result := $F8F4EE;
    if (State and $200) <> 0 then Fill := $504132;
    if (State and 4) <> 0 then Fill := $6F5337;
  end;
  if not Button.Enabled then begin
    if Kind = LicenseTab then begin
      Fill := $FFDDC9;
      Result := $371F11;
    end else
      Result := $938577;
  end;
  { WM_QUERYUISTATE: expose a focus ring during keyboard navigation. }
  if Button.Focused and ((SendMessage(Button.Handle, $129, 0, 0) and 1) = 0) then
    Pill(Mask.Canvas, W, H, 0, $FFB784);
  Pill(Mask.Canvas, W, H, D, Fill);
end;

procedure PaintSurface(Index, DC: Integer);
var
  Control: TWinControl;
  Button: TNewButton;
  Face, Mask: TBitmap;
  W, H, Radius, Done: Integer;
  Ink: TColor;
  S: String;
begin
  Button := nil;
  Control := Surfaces[Index];
  W := Control.Width;
  H := Control.Height;
  Face := TBitmap.Create;
  Mask := TBitmap.Create;
  try
    Face.Width := W;
    Face.Height := H;
    DrawThemeParentBackground(Control.Handle, Face.Canvas.Handle, 0);
    Mask.Width := W * Supersample;
    Mask.Height := H * Supersample;
    StretchBlt(Mask.Canvas.Handle, 0, 0, Mask.Width, Mask.Height, Face.Canvas.Handle, 0, 0, W, H, $CC0020);
    Mask.Canvas.Pen.Style := psClear;
    case Kinds[Index] of
      Field: begin
        Radius := ScaleX(24) * Supersample;
        Mask.Canvas.Brush.Color := $594433;
        Mask.Canvas.RoundRect(0, 0, Mask.Width, Mask.Height, Radius, Radius);
        Mask.Canvas.Brush.Color := SurfaceColor;
        Mask.Canvas.RoundRect(Supersample, Supersample, Mask.Width - Supersample,
          Mask.Height - Supersample, Radius, Radius);
      end;
      Progress: begin
        Pill(Mask.Canvas, Mask.Width, Mask.Height, 0, $544134);
        Done := Mask.Width * Percent div 100;
        if Done > 0 then Pill(Mask.Canvas, Done, Mask.Height, 0, $FFD39A);
      end;
      else begin
        Button := TNewButton(Control);
        Ink := ButtonFace(Button, Kinds[Index], Mask);
      end;
    end;
    SetStretchBltMode(Face.Canvas.Handle, 4); { HALFTONE }
    StretchBlt(Face.Canvas.Handle, 0, 0, W, H, Mask.Canvas.Handle, 0, 0, Mask.Width, Mask.Height, $CC0020);
    if Button <> nil then begin
      S := Button.Caption;
      StringChangeEx(S, '&', '', True);
      Face.Canvas.Font.Assign(Button.Font);
      Face.Canvas.Font.Color := Ink;
      Face.Canvas.Brush.Style := bsClear;
      Face.Canvas.TextOut((W - Face.Canvas.TextWidth(S)) div 2,
        (H - Face.Canvas.TextHeight(S)) div 2, S);
    end;
    StretchBlt(DC, 0, 0, W, H, Face.Canvas.Handle, 0, 0, W, H, $CC0020);
  finally
    Mask.Free;
    Face.Free;
  end;
end;

function SurfaceProc(Wnd, Msg, WParam, LParam, ID, Data: LongWord): LongWord;
var
  Info: TPaintInfo;
  DC: Integer;
begin
  Result := 0;
  case Msg of
    $F: begin { WM_PAINT }
      DC := BeginPaint(Wnd, Info);
      try
        PaintSurface(ID, DC);
      finally
        EndPaint(Wnd, Info);
      end;
    end;
    $318: PaintSurface(ID, WParam); { WM_PRINTCLIENT }
    $14: Result := 1; { WM_ERASEBKGND }
    else Result := DefSubclassProc(Wnd, Msg, WParam, LParam);
  end;
end;

procedure StyleSurface(Control: TWinControl; Kind: TSurface);
var
  Index: Integer;
begin
  if PaintProc = 0 then PaintProc := CreateCallback(@SurfaceProc);
  Index := GetArrayLength(Surfaces);
  SetArrayLength(Surfaces, Index + 1);
  SetArrayLength(Kinds, Index + 1);
  Surfaces[Index] := Control;
  Kinds[Index] := Kind;
  SetWindowSubclass(Control.Handle, PaintProc, Index, 0);
end;

procedure LayoutProgress;
begin
  with WizardForm do begin
    FilenameLabel.Hide;
    StatusLabel.Top := ScaleY(40);
    StatusLabel.Width := InstallingPage.Width - ScaleX(68);
    ProgressGauge.SetBounds(0, StatusLabel.Top + ScaleY(32), InstallingPage.Width, ScaleY(9));
    StyleSurface(ProgressGauge, Progress);
    InstallPercent := TNewStaticText.Create(InstallingPage);
    InstallPercent.Parent := InstallingPage;
    InstallPercent.AutoSize := False;
    InstallPercent.Alignment := taRightJustify;
    InstallPercent.SetBounds(StatusLabel.Width, StatusLabel.Top, ScaleX(68), StatusLabel.Height);
    InstallPercent.Caption := '0%';
  end;
end;

procedure CurInstallProgressChanged(CurProgress, MaxProgress: Integer);
var
  Value: Integer;
begin
  if (InstallPercent = nil) or (MaxProgress <= 0) then Exit;
  Value := Trunc(100.0 * CurProgress / MaxProgress);
  if Value = Percent then Exit;
  Percent := Value;
  InstallPercent.Caption := IntToStr(Value) + '%';
  WizardForm.ProgressGauge.Invalidate;
end;

procedure StyleAction(Button: TNewButton; Kind: TSurface);
begin
  Button.Cursor := crHand;
  Button.Font.Size := 10;
  StyleSurface(Button, Kind);
end;

procedure FrameField(Edit: TWinControl; X, Y, W, H: Integer);
var
  Frame: TPanel;
begin
  Frame := TPanel.Create(Edit.Parent);
  Frame.Parent := Edit.Parent;
  Frame.SetBounds(X, Y, W, H);
  Frame.SendToBack;
  StyleSurface(Frame, Field);
  Edit.SetBounds(X + ScaleX(14), Y + ScaleY(11), W - ScaleX(28), H - ScaleY(22));
end;

procedure DeinitializeSetup;
var
  I: Integer;
begin
  if ScrollProc <> 0 then
    RemoveWindowSubclass(WizardForm.ReadyMemo.Handle, ScrollProc, 0);
  for I := 0 to GetArrayLength(Surfaces) - 1 do
    RemoveWindowSubclass(Surfaces[I].Handle, PaintProc, I);
end;
