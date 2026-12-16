using System;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using System.Collections.Generic;
using System.Web.Script.Serialization;
using Windows.Data.Pdf;
using Windows.Globalization;
using Windows.Storage;
using Windows.Storage.Streams;
using Windows.Media.Ocr;
using Windows.Graphics.Imaging;

// Windows 10/11. All processing is local. No service, network or credentials.
class ToyotaLocal {
    static void WaitFor(Windows.Foundation.IAsyncInfo op){
        var watch=System.Diagnostics.Stopwatch.StartNew();
        while(op.Status==Windows.Foundation.AsyncStatus.Started){
            if(watch.Elapsed.TotalSeconds>90){op.Cancel(); throw new TimeoutException();}
            System.Threading.Thread.Sleep(10);
        }
    }
    static T Read<T>(Windows.Foundation.IAsyncOperation<T> op){WaitFor(op);return op.GetResults();}
    static void Read(Windows.Foundation.IAsyncAction op){WaitFor(op);op.GetResults();}
    [MTAThread]
    static int Main(string[] args) {
        try {
            if (args.Length < 2 || args.Length > 3) {
                Console.Error.WriteLine("ToyotaLocal INPUT.pdf NEW-OUTPUT.json [en-US|ru]");
                return 2;
            }
            return Run(args[0],args[1],args.Length>2?args[2]:"en-US");
        } catch (Exception e) {
            Console.Error.WriteLine("OCR stopped: " + e.GetType().Name + " " + e.Message);
            return 1;
        }
    }
    static int Run(string input, string output, string language) {
        if(File.Exists(output)) throw new IOException("Output already exists.");
        if(new FileInfo(input).Length>10485760) throw new IOException("File over 10 MiB.");
        var engine=OcrEngine.TryCreateFromLanguage(new Language(language));
        if(engine==null) throw new ArgumentException("Windows OCR language not installed.");
        var file=Read(StorageFile.GetFileFromPathAsync(Path.GetFullPath(input)));
        var doc=Read(PdfDocument.LoadFromFileAsync(file));
        if(doc.PageCount==0 || doc.PageCount>100) throw new IOException("Expected 1-100 pages.");
        var pages=new List<object>();
        int errors=0;
        for(uint i=0;i<doc.PageCount;i++){
            try{
                using(var page=doc.GetPage(i))
                using(var mem=new InMemoryRandomAccessStream()){
                    var opt=new PdfPageRenderOptions();
                    opt.DestinationWidth=(uint)Math.Min(1600,2400*page.Size.Width/page.Size.Height);
                    Read(page.RenderToStreamAsync(mem,opt));
                    mem.Seek(0);
                    var decoder=Read(BitmapDecoder.CreateAsync(mem));
                    using(var bmp=Read(decoder.GetSoftwareBitmapAsync())){
                        var result=Read(engine.RecognizeAsync(bmp));
                        var lines=new List<object>();
                        foreach(var line in result.Lines) {
                            if(line.Words.Count==0) continue;
                            var pos=line.Words[0].BoundingRect;
                            lines.Add(new {text=line.Text,x=Math.Round(pos.X/bmp.PixelWidth,4),y=Math.Round(pos.Y/bmp.PixelHeight,4)});
                        }
                        pages.Add(new {page=i+1,status="review",lines=lines});
                        Console.WriteLine("Page {0} / {1}   lines {2}",i+1,doc.PageCount,lines.Count);
                    }
                }
            } catch(Exception e){
                errors++;
                pages.Add(new {page=i+1,status="failed",lines=new object[0]});
                Console.Error.WriteLine("Page {0} failed: {1}",i+1,e.GetType().Name);
            }
        }
        var js=new JavaScriptSerializer {MaxJsonLength=16000000};
        string data=js.Serialize(new {language=language,page_count=doc.PageCount,pages=pages});
        using(var stream=new FileStream(output,FileMode.CreateNew,FileAccess.Write))
        using(var writer=new StreamWriter(stream,new UTF8Encoding(false))) writer.Write(data);
        return errors==0?0:3;
    }
}
