{ The website sky is exported with bleed for independent motion of the layers.
  Scale once per frame instead of once per native control repaint. }
function SetTimer(Wnd, ID, Interval, Callback: LongWord): LongWord;
  external 'SetTimer@user32.dll stdcall';
function KillTimer(Wnd, ID: LongWord): Boolean;
  external 'KillTimer@user32.dll stdcall';
function IsIconic(Wnd: LongWord): Boolean;
  external 'IsIconic@user32.dll stdcall';
function SystemParametersInfo(Action, Param: LongWord; var Value: Integer; Flags: LongWord): Boolean;
  external 'SystemParametersInfoW@user32.dll stdcall';

var
  SkyTimer: LongWord;
  Started: Int64;
  Aurora, Waves, Stars, Sky, Frame: TBitmap;
  Rendering: Boolean;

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

procedure StopSky;
begin
  if SkyTimer <> 0 then KillTimer(0, SkyTimer);
  SkyTimer := 0;
end;

procedure RenderSky(Ticks: LongWord);
var
  X, Y, Light, Pulse, I, Left: Integer;
begin
  X := Round(49 * Sin(Ticks / 3700.0));
  Y := Round(24 * Sin(Ticks / 2600.0));
  StretchBlt(Sky.Canvas.Handle, 0, 0, 994, 720, Aurora.Canvas.Handle, 53 - X, 30 - Y, 994, 720, $CC0020);
  Light := 191 + Round(64 * Sin(Ticks / 1600.0));
  AlphaBlend(Sky.Canvas.Handle, 0, 0, 994, 720, Stars.Canvas.Handle, 53, 30 + Y div 3,
    994, 720, $01000000 + Light * $10000);
  AlphaBlend(Sky.Canvas.Handle, 0, 210 - Y, 994, 385, Waves.Canvas.Handle, 53 + X, 0, 994, 385, $01FF0000);
  { Repeat a narrow highlight across the wave crests, fading at both edges. }
  Pulse := (Ticks div 6) mod 560;
  for I := -5 to 5 do begin
    Left := (Pulse + 560 + I * 9) mod 560;
    Light := (6 - Round(Abs(I))) * 28;
    while Left < Sky.Width do begin
      AlphaBlend(Sky.Canvas.Handle, Left, 210 - Y, 9, Waves.Height, Waves.Canvas.Handle,
        53 + X + Left, 0, 9, Waves.Height, $01000000 + Light * $10000);
      Left := Left + 560;
    end;
  end;
  if Frame.Width <> WizardForm.ClientWidth then Frame.Width := WizardForm.ClientWidth;
  if Frame.Height <> WizardForm.ClientHeight then Frame.Height := WizardForm.ClientHeight;
  SetStretchBltMode(Frame.Canvas.Handle, 4); { HALFTONE resets with the device context. }
  StretchBlt(Frame.Canvas.Handle, 0, 0, Frame.Width, Frame.Height, Sky.Canvas.Handle,
    0, 0, Sky.Width, Sky.Height, $CC0020);
  WizardSetBackImage([Frame], False, True, 255);
end;

procedure SkyTick(Wnd, Msg, ID, Ticks: LongWord);
begin
  if (SkyTimer <> ID) or Rendering or IsIconic(WizardForm.Handle) or
     (WizardForm.CurPageID = wpReady) then Exit;
  Rendering := True;
  try
    RenderSky((GetTickCount64 - Started) mod $100000000);
  except
    StopSky;
    Log('Stopped wizard animation: ' + GetExceptionMessage);
  end;
  Rendering := False;
end;

procedure StartSky;
var
  Animations: Integer;
begin
  if HighContrastActive or not IsDarkInstallMode then Exit;
  try
    Aurora := LoadArtwork('aurora.png');
    Waves := LoadArtwork('waves.png');
    Stars := LoadArtwork('stars.png');
    Sky := TBitmap.Create;
    Sky.Width := 994;
    Sky.Height := 720;
    Frame := TBitmap.Create;
    Started := GetTickCount64;
    RenderSky(0);
    { SPI_GETCLIENTAREAANIMATION }
    if SystemParametersInfo($1042, 0, Animations, 0) and (Animations <> 0) then
      SkyTimer := SetTimer(0, 0, 66, CreateCallback(@SkyTick));
  except
    Log('Using static wizard background: ' + GetExceptionMessage);
  end;
end;

<event('DeinitializeSetup')>
procedure ReleaseSky;
begin
  StopSky;
  if Frame <> nil then Frame.Free;
  if Sky <> nil then Sky.Free;
  if Waves <> nil then Waves.Free;
  if Stars <> nil then Stars.Free;
  if Aurora <> nil then Aurora.Free;
end;
