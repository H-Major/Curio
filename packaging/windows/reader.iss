{ Keep the memo's native scrolling and line wrapping. Its parent clips the
  non-client scrollbar, so the theme cannot repaint arrows on hover. }
type
  TReaderScroll = record
    Size, Mask, Minimum, Maximum, PageSize, Position, TrackPosition: Integer;
  end;

function GetScrollInfo(Wnd, Bar: Integer; var Info: TReaderScroll): Boolean;
  external 'GetScrollInfo@user32.dll stdcall';
function SetCapture(Wnd: Integer): Integer;
  external 'SetCapture@user32.dll stdcall';
function ReleaseCapture: Boolean;
  external 'ReleaseCapture@user32.dll stdcall';

var
  ReaderStrip: TPanel;
  ReaderProc: LongWord;
  ThumbTop, ThumbHeight, LastLine, GrabOffset: Integer;
  Dragging: Boolean;

procedure SyncReader;
var
  Info: TReaderScroll;
  Y, H: Integer;
begin
  Info.Size := SizeOf(Info);
  Info.Mask := 7; { SIF_RANGE or SIF_PAGE or SIF_POS }
  if not GetScrollInfo(WizardForm.ReadyMemo.Handle, 1, Info) then Exit;
  LastLine := Info.Maximum - Info.Minimum + 1 - Info.PageSize;
  H := 0;
  Y := 0;
  if LastLine > 0 then begin
    H := ReaderStrip.Height * Info.PageSize div (LastLine + Info.PageSize);
    if H < ScaleY(32) then H := ScaleY(32);
    Y := (ReaderStrip.Height - H) * (Info.Position - Info.Minimum) div LastLine;
  end;
  if (ThumbTop = Y) and (ThumbHeight = H) then Exit;
  ThumbTop := Y;
  ThumbHeight := H;
  ReaderStrip.Invalidate;
end;

function MemoProc(Wnd, Msg, WParam, LParam, ID, Data: LongWord): LongWord;
begin
  Result := DefSubclassProc(Wnd, Msg, WParam, LParam);
  case Msg of
    $F, $100, $115, $20A, $B1, $B6, $B7: SyncReader;
  end;
end;

procedure PaintThumb(Mask: TBitmap);
var
  X, D: Integer;
begin
  Mask.Canvas.Brush.Color := SurfaceColor;
  Mask.Canvas.Rectangle(0, 0, Mask.Width + 1, Mask.Height + 1);
  if ThumbHeight = 0 then Exit;
  D := ScaleX(6) * Supersample;
  X := (Mask.Width - D) div 2;
  Mask.Canvas.Brush.Color := $CEB29D;
  Mask.Canvas.RoundRect(X, ThumbTop * Supersample, X + D,
    (ThumbTop + ThumbHeight) * Supersample, D, D);
end;

procedure ReaderMouse(Msg, WParam, LParam: LongWord);
var
  Y, Travel, Target, Memo: Integer;
begin
  Memo := WizardForm.ReadyMemo.Handle;
  Y := LParam shr 16;
  if Y >= 32768 then Y := Y - 65536;
  case Msg of
    $201: begin { WM_LBUTTONDOWN }
      if ThumbHeight = 0 then Exit;
      GrabOffset := Y - ThumbTop;
      if GrabOffset < 0 then
        SendMessage(Memo, $115, 2, 0) { SB_PAGEUP }
      else if GrabOffset >= ThumbHeight then
        SendMessage(Memo, $115, 3, 0) { SB_PAGEDOWN }
      else begin
        SetCapture(ReaderStrip.Handle);
        Dragging := True;
      end;
    end;
    $200: if Dragging then begin
      Travel := ReaderStrip.Height - ThumbHeight;
      if Travel <= 0 then Exit;
      Y := Y - GrabOffset;
      if Y < 0 then Y := 0;
      if Y > Travel then Y := Travel;
      Target := (Y * LastLine + Travel div 2) div Travel;
      SendMessage(Memo, $B6, 0, Target - SendMessage(Memo, $CE, 0, 0)); { EM_LINESCROLL }
    end;
    $202: if Dragging then ReleaseCapture;
    $215: Dragging := False; { WM_CAPTURECHANGED }
    $20A: SendMessage(Memo, Msg, WParam, LParam);
  end;
end;
