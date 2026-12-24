// ND뷰어의 그림 변환 부품. 쓰기: ndimg 원본 결과 [--w 최대폭] [--pct 비율] [--rot 각도] [--gray] [--strip] [--q 품질] [--flip] [--flop] [--all] [--dpi n]
using System; using System.IO; using System.Globalization; using System.Text; using ImageMagick;
static class Ndimg
{
    static int Main(string[] a)
    {
        Console.OutputEncoding = new UTF8Encoding(false);
        try { Run(a); return 0; } catch (Exception e) { Console.Error.WriteLine(e.Message); return 1; }
    }
    static void Run(string[] a)
    {
        string from = a[0], to = a[1]; int w = 0, q = 0, dpi = 0; double pct = 0, rot = 0; bool gray = false, strip = false, all = false, flip = false, flop = false;
        for (int i = 2; i < a.Length; i++) switch (a[i])
        {
            case "--w": w = int.Parse(a[++i]); break; case "--pct": pct = double.Parse(a[++i], CultureInfo.InvariantCulture); break; case "--rot": rot = double.Parse(a[++i], CultureInfo.InvariantCulture); break; case "--q": q = int.Parse(a[++i]); break; case "--dpi": dpi = int.Parse(a[++i]); break;
            case "--gray": gray = true; break; case "--strip": strip = true; break; case "--all": all = true; break; case "--flip": flip = true; break; case "--flop": flop = true; break;
        }
        string e = Path.GetExtension(to).ToLowerInvariant(), fe = Path.GetExtension(from).ToLowerInvariant(); bool vector = fe == ".svg" || fe == ".svgz" || fe == ".emf" || fe == ".wmf"; bool anim = e == ".gif" || e == ".webp" || e == ".apng" || e == ".tif" || e == ".tiff" || e == ".pdf";
        var rs = new MagickReadSettings(); if (vector) { rs.Density = new Density(dpi > 0 ? dpi : 192); rs.BackgroundColor = MagickColors.Transparent; }
        using (var c = new MagickImageCollection())
        {
            c.Read(from, rs); if (c.Count == 0) throw new InvalidDataException("그림이 없습니다."); bool psd = fe == ".psd" || fe == ".psb"; // 첫 장이 합쳐진 그림
            if (e == ".ico") { using (var m = (MagickImage)c[0].Clone()) { m.AutoOrient(); m.BackgroundColor = MagickColors.Transparent; uint s = Math.Min(256u, Math.Max(16u, Math.Max(m.Width, m.Height))); m.Resize(s, s); m.Extent(s, s, Gravity.Center); m.Settings.SetDefine(MagickFormat.Ico, "auto-resize", "256,128,64,48,32,16"); m.Write(to); } return; }
            if (c.Count > 1 && !psd && fe != ".tif" && fe != ".tiff" && fe != ".ico" && fe != ".cur") c.Coalesce();
            if (!(anim && !psd) && !all) while (c.Count > 1) c.RemoveAt(c.Count - 1); if (psd) while (c.Count > 1) c.RemoveAt(c.Count - 1);
            foreach (var m in c)
            {
                m.AutoOrient(); if (rot != 0) m.Rotate(rot); if (flip) m.Flip(); if (flop) m.Flop(); if (w > 0 && (m.Width > w || m.Height > w)) m.Resize((uint)w, (uint)w); if (pct > 0) m.Resize(new Percentage(pct)); if (gray) m.Grayscale(); if (strip) { var icc = m.GetColorProfile(); m.Strip(); if (icc != null) m.SetProfile(icc); }
                if (dpi > 0) m.Density = new Density(dpi); if (q > 0) m.Quality = (uint)q; else if (e == ".jpg" || e == ".jpeg") m.Quality = 93;
                if (e == ".jpg" || e == ".jpeg" || e == ".bmp" || e == ".pdf") { m.BackgroundColor = MagickColors.White; m.Alpha(AlphaAction.Remove); if (m.ColorSpace == ColorSpace.CMYK) m.TransformColorSpace(ColorProfiles.SRGB); }
            }
            if (c.Count > 1 && all && !anim) { string d = Path.GetDirectoryName(to), n = Path.GetFileNameWithoutExtension(to); for (int i = 0; i < c.Count; i++) c[i].Write(Path.Combine(d, n + "_" + (i + 1).ToString("D" + c.Count.ToString().Length) + e)); return; }
            if (c.Count > 1) c.Write(to); else c[0].Write(to);
        }
    }
}
