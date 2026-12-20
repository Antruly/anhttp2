use std::io::{self, BufRead, Write};
use verilith_h2::{parse, Frame, Parsed};

fn hex_decode(s: &str) -> Vec<u8> {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len() / 2);
    let mut i = 0;
    while i + 1 < b.len() {
        let hi = (b[i] as char).to_digit(16).unwrap_or(0) as u8;
        let lo = (b[i + 1] as char).to_digit(16).unwrap_or(0) as u8;
        out.push((hi << 4) | lo);
        i += 2;
    }
    out
}

fn main() {
    let stdin = io::stdin();
    let stdout = io::stdout();
    let mut out = stdout.lock();
    for line in stdin.lock().lines() {
        let line = line.unwrap();
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        let mut it = line.split_whitespace();
        let max: u32 = it.next().unwrap().parse().unwrap();
        let data = hex_decode(it.next().unwrap_or(""));
        match parse(&data, max) {
            Parsed::Incomplete(need) => writeln!(out, "INC {}", need).unwrap(),
            Parsed::ConnError(code) => writeln!(out, "CERR {}", code).unwrap(),
            Parsed::StreamError { stream, code, .. } => {
                writeln!(out, "SERR {} {}", stream, code).unwrap()
            }
            Parsed::Frame(f, _n) => {
                let base = data.as_ptr() as usize;
                let flags = data[4];
                let hlen = ((data[0] as usize) << 16)
                    | ((data[1] as usize) << 8)
                    | (data[2] as usize);
                let (ty, stream, data_off, data_len, pad, hp, excl, dep, weight,
                     code, last_stream, promised, opaque, setcount) = match &f {
                    Frame::Data { stream, pad, data, .. } => {
                        (0usize, *stream as usize, data.as_ptr() as usize - base,
                         data.len(), pad.unwrap_or(0) as usize, 0usize, 0usize,
                         0usize, 0usize, 0usize, 0usize, 0usize, 0u64, 0usize)
                    }
                    Frame::Headers { stream, pad, priority, fragment, .. } => {
                        let (hp, excl, dep, wt) = match priority {
                            Some(p) => (1usize, if p.exclusive { 1 } else { 0 },
                                        p.dependency as usize, p.weight as usize),
                            None => (0, 0, 0, 0),
                        };
                        (1usize, *stream as usize, fragment.as_ptr() as usize - base,
                         fragment.len(), pad.unwrap_or(0) as usize, hp, excl, dep, wt,
                         0usize, 0usize, 0usize, 0u64, 0usize)
                    }
                    Frame::Priority { stream, prio } => {
                        (2usize, *stream as usize, 9, 5, 0, 1,
                         if prio.exclusive { 1 } else { 0 }, prio.dependency as usize,
                         prio.weight as usize, 0, 0, 0, 0u64, 0)
                    }
                    Frame::RstStream { stream, code: c } => {
                        (3usize, *stream as usize, 9, 4, 0, 0, 0, 0, 0,
                         *c as usize, 0, 0, 0u64, 0)
                    }
                    Frame::Settings { params, .. } => {
                        (4usize, 0, 9, hlen, 0, 0, 0, 0, 0, 0, 0, 0, 0u64, params.len())
                    }
                    Frame::PushPromise { stream, pad, promised, fragment, .. } => {
                        (5usize, *stream as usize, fragment.as_ptr() as usize - base,
                         fragment.len(), pad.unwrap_or(0) as usize, 0, 0, 0, 0,
                         0, 0, *promised as usize, 0u64, 0)
                    }
                    Frame::Ping { opaque, .. } => {
                        (6usize, 0, 9, 8, 0, 0, 0, 0, 0, 0, 0, 0, *opaque, 0)
                    }
                    Frame::GoAway { last_stream, code: c, debug } => {
                        (7usize, 0, debug.as_ptr() as usize - base, debug.len(), 0,
                         0, 0, 0, 0, *c as usize, *last_stream as usize, 0, 0u64, 0)
                    }
                    Frame::WindowUpdate { stream, increment } => {
                        (8usize, *stream as usize, 9, 4, 0, 0, 0, 0, 0,
                         *increment as usize, 0, 0, 0u64, 0)
                    }
                    Frame::Continuation { stream, fragment, .. } => {
                        (9usize, *stream as usize, fragment.as_ptr() as usize - base,
                         fragment.len(), 0, 0, 0, 0, 0, 0, 0, 0, 0u64, 0)
                    }
                    Frame::Unknown { ty, flags: uf, stream, payload } => {
                        let _ = flags;
                        (*ty as usize, *stream as usize,
                         payload.as_ptr() as usize - base, payload.len(), 0, 0, 0,
                         0, 0, 0, 0, 0, 0u64, 0)
                    }
                };
                writeln!(out, "FRAME {} {} {} {} 9 {} {} {} {} {} {} {} {} {} {} {} {} {}",
                    ty, flags, stream,
                    hlen, hlen,
                    data_off, data_len, pad,
                    hp, excl, dep, weight,
                    code, last_stream, promised, opaque, setcount).unwrap();
            }
        }
    }
}
