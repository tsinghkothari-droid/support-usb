using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

public static class SupportUsbWindowsDisk
{
    private const uint GenericReadWrite = 0xc0000000;
    private const uint ShareReadWrite = 3;
    private const uint OpenExisting = 3;
    private const uint WriteThrough = 0x80000000;
    private const uint LockVolume = 0x00090018;
    private const uint DismountVolume = 0x00090020;
    private const uint GetDeviceNumber = 0x002d1080;

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true, ExactSpelling = true)]
    private static extern SafeFileHandle CreateFileW(
        string name, uint access, uint sharing, IntPtr attributes, uint disposition, uint flags, IntPtr template);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool DeviceIoControl(
        SafeFileHandle disk, uint request, IntPtr input, uint inputSize,
        [Out] byte[] output, uint outputSize, out uint returned, IntPtr overlapped);

    public static SafeFileHandle Open(string path)
    {
        SafeFileHandle handle = CreateFileW(
            path, GenericReadWrite, ShareReadWrite, IntPtr.Zero, OpenExisting, WriteThrough, IntPtr.Zero);
        if (handle.IsInvalid)
        {
            int error = Marshal.GetLastWin32Error();
            handle.Dispose();
            throw new Win32Exception(error);
        }
        return handle;
    }

    public static void Lock(SafeFileHandle volume)
    {
        Control(volume, LockVolume, null);
    }

    public static void Dismount(SafeFileHandle volume)
    {
        Control(volume, DismountVolume, null);
    }

    public static uint DeviceNumber(SafeFileHandle disk)
    {
        byte[] result = new byte[12];
        if (Control(disk, GetDeviceNumber, result) != result.Length)
        {
            throw new IOException("Windows did not return a disk device number.");
        }
        return BitConverter.ToUInt32(result, 4);
    }

    private static uint Control(SafeFileHandle handle, uint request, byte[] output)
    {
        uint size = output == null ? 0u : (uint)output.Length;
        uint returned;
        if (!DeviceIoControl(handle, request, IntPtr.Zero, 0, output, size, out returned, IntPtr.Zero))
        {
            throw new Win32Exception(Marshal.GetLastWin32Error());
        }
        return returned;
    }
}
