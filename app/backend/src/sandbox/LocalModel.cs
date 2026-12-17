// Runs inside the same AppContainer as ACP. The only OS handles shared with
// the application are the framed streams on stdin/stdout. No network targets
// are accepted from the container; the host validates individual HTTP requests.
using System;
using System.Collections.Concurrent;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;

public static class LocalModel {
    const int MaxFrame = 65536;
    static readonly BinaryWriter Output = new BinaryWriter(Console.OpenStandardOutput());
    static readonly ConcurrentDictionary<int,TcpClient> Clients = new ConcurrentDictionary<int,TcpClient>();
    static int Next;

    static void Frame(int id, byte[] data, int size) {
        lock(Output) {
            Output.Write(id);
            Output.Write(size);
            Output.Write(data, 0, size);
            Output.Flush();
        }
    }

    static void Receive(object item) {
        int id = (int)item;
        byte[] buffer = new byte[16384];
        try {
            TcpClient client;
            if (!Clients.TryGetValue(id, out client)) return;
            var stream = client.GetStream();
            int n;
            while ((n = stream.Read(buffer, 0, buffer.Length)) > 0)
                Frame(id, buffer, n);
        } catch (IOException) {
        } catch (ObjectDisposedException) {
        } finally {
            Frame(id, buffer, 0);
        }
    }

    static void Send() {
        var input = new BinaryReader(Console.OpenStandardInput());
        try {
            while (true) {
                int id = input.ReadInt32();
                int size = input.ReadInt32();
                if (size < 0 || size > MaxFrame) break;
                var bytes = input.ReadBytes(size);
                if (bytes.Length != size) break;
                TcpClient client;
                if (!Clients.TryGetValue(id, out client)) continue;
                if (size > 0) {
                    try {
                        client.GetStream().Write(bytes, 0, size);
                        continue;
                    } catch (IOException) {
                    } catch (ObjectDisposedException) {}
                }
                if (Clients.TryRemove(id, out client)) client.Close();
            }
        } catch (IOException) {}
        Environment.Exit(0);
    }

    public static void Main() {
        var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start(8);
        Output.Write(((IPEndPoint)listener.LocalEndpoint).Port);
        Output.Flush();
        new Thread(Send) { IsBackground = true }.Start();
        while (true) {
            var client = listener.AcceptTcpClient();
            if (Clients.Count >= 8) { client.Close(); continue; }
            client.SendTimeout = 10000;
            client.ReceiveTimeout = 610000;
            int id = ++Next;
            Clients[id] = client;
            ThreadPool.QueueUserWorkItem(Receive, id);
        }
    }
}
