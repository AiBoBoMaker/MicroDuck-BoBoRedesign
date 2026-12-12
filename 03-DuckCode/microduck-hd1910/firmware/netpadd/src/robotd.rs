use std::path::Path;
use std::time::Duration;

use duck_ipc_proto as proto;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::UnixStream;

const ANSWER: Duration = Duration::from_secs(1);

pub struct Robotd {
    stream: BufReader<UnixStream>,
    next_id: u64,
    write_timeout: Duration,
}

fn timed_out(what: &str) -> std::io::Error {
    std::io::Error::new(
        std::io::ErrorKind::TimedOut,
        format!("robotd {what} timed out"),
    )
}

impl Robotd {
    pub async fn connect(path: &Path, write_timeout: Duration) -> std::io::Result<Self> {
        let stream = UnixStream::connect(path).await?;
        Ok(Self {
            stream: BufReader::new(stream),
            next_id: 1,
            write_timeout,
        })
    }

    pub async fn write(&mut self, bytes: &[u8]) -> std::io::Result<()> {
        tokio::time::timeout(self.write_timeout, self.stream.get_mut().write_all(bytes))
            .await
            .map_err(|_| timed_out("write"))?
    }

    pub async fn notify(&mut self, call: &proto::Call) -> std::io::Result<()> {
        let mut line = serde_json::to_vec(&proto::Request::notify(call))?;
        line.push(b'\n');
        self.write(&line).await
    }

    pub async fn request(&mut self, call: &proto::Call) -> std::io::Result<Option<proto::Response>> {
        let id = proto::Id::Number(self.next_id);
        self.next_id += 1;
        let mut line = serde_json::to_vec(&proto::Request::call(id, call))?;
        line.push(b'\n');
        self.write(&line).await?;
        let mut answer = String::new();
        let n = tokio::time::timeout(ANSWER, self.stream.read_line(&mut answer))
            .await
            .map_err(|_| timed_out("answer"))??;
        if n == 0 {
            return Err(std::io::ErrorKind::UnexpectedEof.into());
        }
        match serde_json::from_str::<proto::Response>(&answer) {
            Ok(r) => Ok(Some(r)),
            Err(e) => {
                tracing::warn!(error = %e, raw = %answer.trim(), "unparsable answer");
                Ok(None)
            }
        }
    }

    pub async fn ask_mode(&mut self) -> std::io::Result<Option<proto::ModeResult>> {
        Ok(self
            .request(&proto::Call::RobotMode)
            .await?
            .and_then(|a| a.result_as::<proto::ModeResult>().ok()))
    }
}
