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

function AlphaBlend(DC, X, Y, W, H, Source, SX, SY, SW, SH, Blend: Integer): Boolean;
  external 'AlphaBlend@msimg32.dll stdcall';

const
  SurfaceColor = $211711;
  BodyColor = $ECD6CC;
  Supersample = 4;
type
  TSurface = (Primary, Secondary, LicenseTab, DeveloperCard, Field, Progress, Reader);
var
  PaintProc: LongWord;
  DeveloperImage: TBitmap;
  Surfaces: array of TWinControl;
  Kinds: array of TSurface;
  InstallPercent: TNewStaticText;
  Percent: Integer;

#include "reader.iss"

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

procedure PaintDeveloperCard(Button: TNewButton; Mask: TBitmap);
var
  State, Y: Integer;
begin
  AlphaBlend(Mask.Canvas.Handle, 0, 0, Mask.Width, Mask.Height,
    DeveloperImage.Canvas.Handle, 0, 0, DeveloperImage.Width, DeveloperImage.Height, $01FF0000);
  State := SendMessage(Button.Handle, $F2, 0, 0);
  if not Button.Focused and ((State and $204) = 0) then Exit;
  { Underline the account on hover or focus without framing the author group. }
  Y := Mask.Height * 84 div 100;
  Mask.Canvas.Pen.Style := psSolid;
  Mask.Canvas.Pen.Width := Supersample;
  Mask.Canvas.Pen.Color := $FFCBAB;
  Mask.Canvas.MoveTo(Mask.Height div 5, Y);
  Mask.Canvas.LineTo(Mask.Width - Mask.Height div 5, Y);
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
      Reader: PaintThumb(Mask);
      DeveloperCard: PaintDeveloperCard(TNewButton(Control), Mask);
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
    $200, $201, $202, $215, $20A:
      if Kinds[ID] = Reader then ReaderMouse(Msg, WParam, LParam)
      else Result := DefSubclassProc(Wnd, Msg, WParam, LParam);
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

procedure LayoutReader;
var
  Clip: TPanel;
begin
  with WizardForm do begin
    Clip := TPanel.Create(ReadyPage);
    Clip.Parent := ReadyPage;
    Clip.BevelOuter := bvNone;
    Clip.StyleElements := [];
    Clip.ParentBackground := False;
    Clip.Color := SurfaceColor;
    Clip.SetBounds(ReadyMemo.Left, ReadyMemo.Top, ReadyMemo.ClientWidth, ReadyMemo.Height);
    ReadyMemo.Parent := Clip;
    ReadyMemo.Left := 0;
    ReadyMemo.Top := 0;
    ReaderStrip := TPanel.Create(ReadyPage);
    ReaderStrip.Parent := ReadyPage;
    ReaderStrip.SetBounds(Clip.Left + Clip.Width, Clip.Top, ReadyMemo.Width - Clip.Width, Clip.Height);
    StyleSurface(ReaderStrip, Reader);
    ReaderProc := CreateCallback(@MemoProc);
    SetWindowSubclass(ReadyMemo.Handle, ReaderProc, 0, 0);
  end;
end;

procedure InstallFeature(X, W: Integer; Title, Body: String);
var
  Heading, Detail: TNewStaticText;
begin
  Heading := TNewStaticText.Create(WizardForm.InstallingPage);
  Heading.Parent := WizardForm.InstallingPage;
  Heading.Font.Size := 12;
  Heading.Font.Style := [fsBold];
  Heading.Caption := Title;
  Heading.Left := X;
  Heading.Top := WizardForm.ProgressGauge.Top + WizardForm.ProgressGauge.Height + ScaleY(52);
  Detail := TNewStaticText.Create(Heading.Parent);
  Detail.Parent := Heading.Parent;
  Detail.AutoSize := False;
  Detail.WordWrap := True;
  Detail.Font.Size := 10;
  Detail.SetBounds(X, Heading.Top + Heading.Height + ScaleY(8), W, 1);
  Detail.Caption := Body;
  Detail.AdjustHeight;
end;

procedure LayoutProgress;
var
  Column: Integer;
begin
  with WizardForm do begin
    FilenameLabel.Hide;
    StatusLabel.Top := ScaleY(10);
    StatusLabel.Width := InstallingPage.Width - ScaleX(68);
    ProgressGauge.SetBounds(0, StatusLabel.Top + ScaleY(24), InstallingPage.Width, ScaleY(9));
    StyleSurface(ProgressGauge, Progress);
    InstallPercent := TNewStaticText.Create(InstallingPage);
    InstallPercent.Parent := InstallingPage;
    InstallPercent.AutoSize := False;
    InstallPercent.Alignment := taRightJustify;
    InstallPercent.SetBounds(StatusLabel.Width, StatusLabel.Top, ScaleX(68), StatusLabel.Height);
    InstallPercent.Caption := '0%';
    Column := (InstallingPage.Width - ScaleX(40)) div 2;
    InstallFeature(0, Column, CustomMessage('BranchTitle'), CustomMessage('BranchBody'));
    InstallFeature(InstallingPage.Width - Column, Column, CustomMessage('FileTitle'), CustomMessage('FileBody'));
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
  if ReaderProc <> 0 then RemoveWindowSubclass(WizardForm.ReadyMemo.Handle, ReaderProc, 0);
  for I := 0 to GetArrayLength(Surfaces) - 1 do
    RemoveWindowSubclass(Surfaces[I].Handle, PaintProc, I);
  if DeveloperImage <> nil then DeveloperImage.Free;
end;
