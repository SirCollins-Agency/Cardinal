//! Deterministic CBOR (RFC 8949 section 4.2.1) with no external dependencies.
//!
//! Encoding rules match `for Android/cardinal_cbor.py` byte for byte:
//! shortest argument encoding, definite lengths, bytewise-sorted map keys, shortest
//! IEEE-754 float that preserves the value, and canonical NaN (`f9 7e 00`).
//!
//! The Rust value model covers 64-bit integers directly. Integers outside the 64-bit range
//! are represented with the CBOR bignum tags 2/3 and non-empty big-endian byte strings, just
//! like the Python encoder emits; the Rust decoder returns them as `Value::Tag`.

use std::fmt;

pub const MAX_DEPTH: usize = 64;
pub const MAX_ITEMS: usize = 100_000;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Error(pub String);

impl Error {
    pub fn new(message: impl Into<String>) -> Self {
        Error(message.into())
    }
}

impl fmt::Display for Error {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(&self.0)
    }
}

impl std::error::Error for Error {}

pub type Result<T> = std::result::Result<T, Error>;

#[derive(Debug, Clone, PartialEq)]
pub enum Value {
    Unsigned(u64),
    /// Represents `-1 - n`.
    Negative(u64),
    Bytes(Vec<u8>),
    Text(String),
    Array(Vec<Value>),
    Map(Vec<(Value, Value)>),
    Tag(u64, Box<Value>),
    Float(f64),
    Bool(bool),
    Null,
    Undefined,
}

impl Value {
    pub fn text(value: &str) -> Value {
        Value::Text(value.to_string())
    }

    pub fn as_u64(&self) -> Option<u64> {
        match self {
            Value::Unsigned(value) => Some(*value),
            _ => None,
        }
    }

    pub fn as_bytes(&self) -> Option<&[u8]> {
        match self {
            Value::Bytes(value) => Some(value),
            _ => None,
        }
    }

    pub fn as_text(&self) -> Option<&str> {
        match self {
            Value::Text(value) => Some(value),
            _ => None,
        }
    }

    pub fn as_array(&self) -> Option<&[Value]> {
        match self {
            Value::Array(value) => Some(value),
            _ => None,
        }
    }

    pub fn as_map(&self) -> Option<&[(Value, Value)]> {
        match self {
            Value::Map(value) => Some(value),
            _ => None,
        }
    }
}

/// Look up an unsigned integer key in a map value.
pub fn map_get<'a>(map: &'a [(Value, Value)], key: u64) -> Option<&'a Value> {
    map.iter()
        .find(|(candidate, _)| matches!(candidate, Value::Unsigned(value) if *value == key))
        .map(|(_, value)| value)
}

pub fn map_get_text<'a>(map: &'a [(Value, Value)], key: &str) -> Option<&'a Value> {
    map.iter()
        .find(|(candidate, _)| matches!(candidate, Value::Text(value) if value == key))
        .map(|(_, value)| value)
}

fn write_head(major: u8, argument: u64, out: &mut Vec<u8>) {
    let prefix = major << 5;
    if argument < 24 {
        out.push(prefix | argument as u8);
    } else if argument <= 0xff {
        out.push(prefix | 24);
        out.push(argument as u8);
    } else if argument <= 0xffff {
        out.push(prefix | 25);
        out.extend_from_slice(&(argument as u16).to_be_bytes());
    } else if argument <= 0xffff_ffff {
        out.push(prefix | 26);
        out.extend_from_slice(&(argument as u32).to_be_bytes());
    } else {
        out.push(prefix | 27);
        out.extend_from_slice(&argument.to_be_bytes());
    }
}

fn half_to_f64_bits(bits: u16) -> u64 {
    let sign = ((bits as u64) & 0x8000) << 48;
    let exponent = ((bits >> 10) & 0x1f) as i32;
    let fraction = (bits & 0x3ff) as f64;
    let magnitude = if exponent == 0 {
        if fraction == 0.0 {
            return sign;
        }
        fraction * 2f64.powi(-24)
    } else if exponent == 31 {
        if fraction == 0.0 {
            f64::INFINITY
        } else {
            return f64::NAN.to_bits();
        }
    } else {
        (1.0 + fraction / 1024.0) * 2f64.powi(exponent - 15)
    };
    magnitude.to_bits() | sign
}

fn decode_half(raw: [u8; 2]) -> f64 {
    let bits = u16::from_be_bytes(raw);
    let sign = if bits & 0x8000 != 0 { -1.0 } else { 1.0 };
    let exponent = ((bits >> 10) & 0x1f) as i32;
    let fraction = (bits & 0x3ff) as f64;
    let magnitude = if exponent == 0 {
        fraction * 2f64.powi(-24)
    } else if exponent == 31 {
        if fraction == 0.0 {
            f64::INFINITY
        } else {
            f64::NAN
        }
    } else {
        (1.0 + fraction / 1024.0) * 2f64.powi(exponent - 15)
    };
    sign * magnitude
}

/// Return the binary16 bit pattern if `value` is exactly representable as an IEEE-754 half.
fn exact_f16(value: f64) -> Option<u16> {
    if value.is_nan() {
        return None;
    }
    let bits = value.to_bits();
    let sign = ((bits >> 63) as u16) << 15;
    let abs_bits = bits & 0x7fff_ffff_ffff_ffff;
    if abs_bits == 0 {
        return Some(sign);
    }
    let exp_raw = ((abs_bits >> 52) & 0x7ff) as i32;
    let fraction = abs_bits & 0x000f_ffff_ffff_ffff;
    if exp_raw == 0x7ff {
        return if fraction == 0 { Some(sign | 0x7c00) } else { None };
    }
    let exponent = exp_raw - 1023;
    if exponent > 15 {
        return None;
    }
    if exponent >= -14 {
        if fraction & ((1u64 << 42) - 1) != 0 {
            return None;
        }
        let mantissa = (fraction >> 42) as u16;
        let half = sign | (((exponent + 15) as u16) << 10) | mantissa;
        return if half_to_f64_bits(half) == bits { Some(half) } else { None };
    }
    if exponent < -24 {
        return None;
    }
    let significand = (1u64 << 52) | fraction;
    let shift = (28 - exponent) as u32; // 43..=52 for exponent in -24..=-15
    if shift >= 64 {
        return None;
    }
    let mask = (1u64 << shift) - 1;
    if significand & mask != 0 {
        return None;
    }
    let mantissa = (significand >> shift) as u16;
    if mantissa == 0 || mantissa > 0x3ff {
        return None;
    }
    let half = sign | mantissa;
    if half_to_f64_bits(half) == bits {
        Some(half)
    } else {
        None
    }
}

fn write_float(value: f64, out: &mut Vec<u8>) {
    if value.is_nan() {
        out.extend_from_slice(&[0xf9, 0x7e, 0x00]);
        return;
    }
    if let Some(bits) = exact_f16(value) {
        out.push(0xf9);
        out.extend_from_slice(&bits.to_be_bytes());
        return;
    }
    let single = value as f32;
    if (single as f64).to_bits() == value.to_bits() {
        out.push(0xfa);
        out.extend_from_slice(&single.to_bits().to_be_bytes());
        return;
    }
    out.push(0xfb);
    out.extend_from_slice(&value.to_bits().to_be_bytes());
}

fn encode_into(value: &Value, depth: usize, budget: &mut usize, out: &mut Vec<u8>) -> Result<()> {
    if depth > MAX_DEPTH {
        return Err(Error::new("value nested too deeply"));
    }
    if *budget == 0 {
        return Err(Error::new("value has too many items"));
    }
    *budget -= 1;
    match value {
        Value::Unsigned(argument) => write_head(0, *argument, out),
        Value::Negative(argument) => write_head(1, *argument, out),
        Value::Bytes(bytes) => {
            write_head(2, bytes.len() as u64, out);
            out.extend_from_slice(bytes);
        }
        Value::Text(text) => {
            write_head(3, text.len() as u64, out);
            out.extend_from_slice(text.as_bytes());
        }
        Value::Array(items) => {
            write_head(4, items.len() as u64, out);
            for item in items {
                encode_into(item, depth + 1, budget, out)?;
            }
        }
        Value::Map(entries) => {
            let mut encoded: Vec<(Vec<u8>, Vec<u8>)> = Vec::with_capacity(entries.len());
            for (key, item) in entries {
                let encoded_key = dumps_internal(key, depth + 1, budget)?;
                let encoded_value = dumps_internal(item, depth + 1, budget)?;
                encoded.push((encoded_key, encoded_value));
            }
            encoded.sort_by(|left, right| left.0.cmp(&right.0));
            for index in 1..encoded.len() {
                if encoded[index - 1].0 == encoded[index].0 {
                    return Err(Error::new("duplicate map key"));
                }
            }
            write_head(5, encoded.len() as u64, out);
            for (key, item) in encoded {
                out.extend_from_slice(&key);
                out.extend_from_slice(&item);
            }
        }
        Value::Tag(tag, inner) => {
            write_head(6, *tag, out);
            encode_into(inner, depth + 1, budget, out)?;
        }
        Value::Float(value) => write_float(*value, out),
        Value::Bool(false) => out.push(0xf4),
        Value::Bool(true) => out.push(0xf5),
        Value::Null => out.push(0xf6),
        Value::Undefined => out.push(0xf7),
    }
    Ok(())
}

fn dumps_internal(value: &Value, depth: usize, budget: &mut usize) -> Result<Vec<u8>> {
    let mut out = Vec::new();
    encode_into(value, depth, budget, &mut out)?;
    Ok(out)
}

/// Deterministically encode a CBOR value.
pub fn dumps(value: &Value) -> Result<Vec<u8>> {
    let mut budget = MAX_ITEMS;
    dumps_internal(value, 0, &mut budget)
}

/// Deterministically encode a CBOR value and return lowercase hex.
pub fn dumps_hex(value: &Value) -> Result<String> {
    Ok(crate::sha256::hex_encode(&dumps(value)?))
}

struct Decoder<'a> {
    data: &'a [u8],
    position: usize,
    items: usize,
}

impl<'a> Decoder<'a> {
    fn new(data: &'a [u8]) -> Self {
        Decoder { data, position: 0, items: 0 }
    }

    fn take(&mut self, count: usize) -> Result<&'a [u8]> {
        let end = self
            .position
            .checked_add(count)
            .ok_or_else(|| Error::new("truncated CBOR input"))?;
        if end > self.data.len() {
            return Err(Error::new("truncated CBOR input"));
        }
        let chunk = &self.data[self.position..end];
        self.position = end;
        Ok(chunk)
    }

    fn argument(&mut self, additional: u8) -> Result<u64> {
        match additional {
            0..=23 => Ok(additional as u64),
            24 => Ok(self.take(1)?[0] as u64),
            25 => {
                let raw = self.take(2)?;
                Ok(u16::from_be_bytes([raw[0], raw[1]]) as u64)
            }
            26 => {
                let raw = self.take(4)?;
                Ok(u32::from_be_bytes([raw[0], raw[1], raw[2], raw[3]]) as u64)
            }
            27 => {
                let raw = self.take(8)?;
                Ok(u64::from_be_bytes([
                    raw[0], raw[1], raw[2], raw[3], raw[4], raw[5], raw[6], raw[7],
                ]))
            }
            _ => Err(Error::new("unsupported additional information")),
        }
    }

    fn item(&mut self, depth: usize) -> Result<Value> {
        if depth > MAX_DEPTH {
            return Err(Error::new("value nested too deeply"));
        }
        self.items += 1;
        if self.items > MAX_ITEMS {
            return Err(Error::new("value has too many items"));
        }
        let initial = self.take(1)?[0];
        let major = initial >> 5;
        let additional = initial & 0x1f;
        match major {
            0 => Ok(Value::Unsigned(self.argument(additional)?)),
            1 => Ok(Value::Negative(self.argument(additional)?)),
            2 => {
                if additional == 31 {
                    return Err(Error::new("indefinite-length strings are not canonical"));
                }
                let length = self.argument(additional)? as usize;
                Ok(Value::Bytes(self.take(length)?.to_vec()))
            }
            3 => {
                if additional == 31 {
                    return Err(Error::new("indefinite-length strings are not canonical"));
                }
                let length = self.argument(additional)? as usize;
                let raw = self.take(length)?;
                let text = std::str::from_utf8(raw)
                    .map_err(|_| Error::new("invalid UTF-8 text string"))?;
                Ok(Value::Text(text.to_string()))
            }
            4 => {
                if additional == 31 {
                    return Err(Error::new("indefinite-length arrays are not canonical"));
                }
                let count = self.argument(additional)? as usize;
                if count > MAX_ITEMS {
                    return Err(Error::new("value has too many items"));
                }
                let mut items = Vec::with_capacity(count.min(1024));
                for _ in 0..count {
                    items.push(self.item(depth + 1)?);
                }
                Ok(Value::Array(items))
            }
            5 => {
                if additional == 31 {
                    return Err(Error::new("indefinite-length maps are not canonical"));
                }
                let count = self.argument(additional)? as usize;
                if count > MAX_ITEMS {
                    return Err(Error::new("value has too many items"));
                }
                let mut entries: Vec<(Value, Value)> = Vec::with_capacity(count.min(1024));
                let mut previous_key: Option<Vec<u8>> = None;
                for _ in 0..count {
                    let start = self.position;
                    let key = self.item(depth + 1)?;
                    let key_bytes = self.data[start..self.position].to_vec();
                    if let Some(previous) = &previous_key {
                        if key_bytes <= *previous {
                            return Err(Error::new("map keys are not in deterministic order"));
                        }
                    }
                    if let Value::Float(number) = &key {
                        if number.is_nan() {
                            return Err(Error::new("NaN map key is not allowed"));
                        }
                    }
                    previous_key = Some(key_bytes);
                    let item = self.item(depth + 1)?;
                    entries.push((key, item));
                }
                Ok(Value::Map(entries))
            }
            6 => {
                let tag = self.argument(additional)?;
                let inner = self.item(depth + 1)?;
                Ok(Value::Tag(tag, Box::new(inner)))
            }
            7 => match additional {
                20 => Ok(Value::Bool(false)),
                21 => Ok(Value::Bool(true)),
                22 => Ok(Value::Null),
                23 => Ok(Value::Undefined),
                25 => {
                    let raw = self.take(2)?;
                    Ok(Value::Float(decode_half([raw[0], raw[1]])))
                }
                26 => {
                    let raw = self.take(4)?;
                    Ok(Value::Float(f32::from_be_bytes([raw[0], raw[1], raw[2], raw[3]]) as f64))
                }
                27 => {
                    let raw = self.take(8)?;
                    Ok(Value::Float(f64::from_be_bytes([
                        raw[0], raw[1], raw[2], raw[3], raw[4], raw[5], raw[6], raw[7],
                    ])))
                }
                _ => Err(Error::new("unsupported simple value")),
            },
            _ => Err(Error::new("unsupported major type")),
        }
    }
}

/// Decode one CBOR item. Map keys must already be in deterministic bytewise order.
/// Indefinite-length items are rejected because canonical encoding never uses them.
pub fn loads(data: &[u8]) -> Result<Value> {
    if data.is_empty() {
        return Err(Error::new("empty CBOR input"));
    }
    let mut decoder = Decoder::new(data);
    let value = decoder.item(0)?;
    if decoder.position != data.len() {
        return Err(Error::new("trailing bytes after CBOR item"));
    }
    Ok(value)
}

/// Whether `data` is exactly the deterministic encoding of its own value.
pub fn is_canonical(data: &[u8]) -> bool {
    match loads(data) {
        Ok(value) => match dumps(&value) {
            Ok(encoded) => encoded == data,
            Err(_) => false,
        },
        Err(_) => false,
    }
}

/// Decode canonical CBOR, rejecting any non-deterministic representation.
pub fn loads_canonical(data: &[u8]) -> Result<Value> {
    let value = loads(data)?;
    if dumps(&value)? != data {
        return Err(Error::new("CBOR input is not canonical"));
    }
    Ok(value)
}

/// SHA-256 of the deterministic encoding of `value`.
pub fn digest(value: &Value) -> Result<[u8; 32]> {
    Ok(crate::sha256::sha256(&dumps(value)?))
}

pub fn digest_hex(value: &Value) -> Result<String> {
    Ok(crate::sha256::hex_encode(&digest(value)?))
}
